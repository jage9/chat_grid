"""Run item rules on the server when their triggers happen."""

from __future__ import annotations

from collections import deque
from collections.abc import Iterable
from typing import TYPE_CHECKING, Any

from ..item_text import render
from .model import coerce
from .registry import RULE_KINDS, RuleContext

if TYPE_CHECKING:
    from ..client import ClientConnection
    from ..item_runtime import ItemRuntime
    from ..protocol_models.items import WorldItem

ITEM_BUDGET = 10
ITEM_BUDGET_WINDOW_MS = 10_000


def _format(value: object) -> str:
    if isinstance(value, bool):
        return "on" if value else "off"
    if isinstance(value, float) and value.is_integer():
        return str(int(value))
    return str(value)


class RuleEngine:
    """Check and run an item's rules for a trigger, within cooldowns and budgets.

    Rules run inline on the path that caused them, after that path's own
    result was sent. Each firing rechecks the current item and stored rules.
    """

    def __init__(self, runtime: ItemRuntime) -> None:
        self.runtime = runtime
        self._cooldowns: dict[tuple[str, str], int] = {}
        self._firings: dict[str, deque[int]] = {}

    # Services used by rule kinds

    def items(self) -> Iterable[WorldItem]:
        """Return the live items."""
        return self.runtime.items.values()

    def now_ms(self) -> int:
        """Return the grid's clock."""
        return self.runtime.item_service.now_ms()

    def state_changed(self) -> None:
        """Save rule state with the world without changing the item's version."""
        self.runtime.request_state_save()

    @staticmethod
    def declaration(item: WorldItem, name: str) -> dict[str, Any] | None:
        """Return a declared variable, or None."""
        return next(
            (
                entry
                for entry in item.params.get("ruleVariables", [])
                if entry["name"] == name
            ),
            None,
        )

    @staticmethod
    def variables(item: WorldItem) -> dict[str, Any]:
        """Return each declared variable's current value."""
        stored = item.ruleState.get("vars", {})
        return {
            entry["name"]: stored.get(entry["name"], entry["initial"])
            for entry in item.params.get("ruleVariables", [])
        }

    @staticmethod
    def visits(actor: ClientConnection) -> set[tuple[str, str]]:
        """Return the (item, rule) pairs this session has already triggered."""
        return actor.rule_visits

    @staticmethod
    def seen(item: WorldItem, rule_id: str) -> dict[str, int]:
        """Return saved account → time memory for one rule."""
        return item.ruleState.setdefault("seen", {}).setdefault(rule_id, {})

    def render(self, ctx: RuleContext, template: str) -> str:
        """Fill placeholders, including current variables."""
        values = dict(ctx.values)
        for name, value in self.variables(ctx.item).items():
            values[f"var:{name}"] = _format(value)
        return render(template, values)

    async def say(self, ctx: RuleContext, template: str, to: str) -> None:
        """Send rendered text to the actor or to a use-text scope."""
        message = self.render(ctx, template)
        if to == "actor":
            if ctx.actor is not None:
                await self.runtime.send_text_to(ctx.actor, message)
            return
        await self.runtime.send_item_text(ctx.item, message, scope=to)

    async def play_sound(self, item: WorldItem, reference: str) -> None:
        """Play a library sound from the item."""
        await self.runtime.play_item_sound(item, reference)

    def change_variable(
        self, ctx: RuleContext, name: str, operation: str, raw: str
    ) -> None:
        """Set or add to a declared variable; an invalid value leaves it unchanged."""
        declaration = self.declaration(ctx.item, name)
        if declaration is None:
            return
        try:
            value = coerce(declaration, self.render(ctx, raw))
            if operation == "add":
                current = self.variables(ctx.item)[name]
                if not isinstance(current, (int, float)) or not isinstance(
                    value, (int, float)
                ):
                    return
                value = coerce(declaration, current + value)
        except ValueError:
            return
        ctx.item.ruleState.setdefault("vars", {})[name] = value
        self.state_changed()

    # Firing

    async def fire(
        self,
        trigger: str,
        item: WorldItem,
        actor: ClientConnection | None,
        result: str | None = None,
    ) -> None:
        """Run every enabled rule on the item whose trigger matches.

        Players watching the item's rules receive each firing's trace.
        """
        for rule_id in [rule["id"] for rule in item.params.get("rules", [])]:
            # Earlier actions can yield to an editor; recheck the stored rule.
            rules = item.params.get("rules", [])
            index = next((i for i, r in enumerate(rules) if r["id"] == rule_id), None)
            if index is None:
                continue
            rule = rules[index]
            if not rule.get("enabled", True) or rule["when"].get("kind") != trigger:
                continue
            trace = await self.run_rule(item, rule, actor, result)
            watchers = self.watchers(item)
            if watchers:
                prefix = f"Rules, {item.title}, rule {index + 1}: "
                for client in watchers:
                    for line in trace:
                        await self.runtime.send_text_to(client, prefix + line)

    def watchers(self, item: WorldItem) -> list[ClientConnection]:
        """Return sessions watching this item's rules that may still edit rules."""
        return [
            client
            for client in self.runtime.clients.values()
            if client.rule_watch == item.id
            and self.runtime.client_has_permission(client, "item.rules")
        ]

    async def run_rule(
        self,
        item: WorldItem,
        rule: dict[str, Any],
        actor: ClientConnection | None,
        result: str | None = None,
        *,
        testing: bool = False,
    ) -> list[str]:
        """Run one stored rule and return a step-by-step trace of what happened.

        A test run skips the cooldown, the item's busy limit and chance, and
        does not use up once-per-person turns.
        """
        parts = (rule["when"], *rule["conditions"], *rule["actions"])
        missing = next((p["kind"] for p in parts if p["kind"] not in RULE_KINDS), None)
        if missing is not None:
            return [f"Skipped: kind '{missing}' is not available."]
        if not self._author_may_run(rule):
            return ["Skipped: the rule's author can no longer edit rules."]
        if not testing and (refusal := self._admit(item, rule)):
            return [f"Skipped: {refusal}"]
        ctx = RuleContext(
            self,
            item,
            rule,
            actor,
            {
                "actor": actor.nickname if actor is not None else "",
                "item": item.title,
                "result": result or "",
            },
        )
        return await self._run(ctx, testing)

    def _author_may_run(self, rule: dict[str, Any]) -> bool:
        author = rule.get("authorId", "")
        online = next(
            (c for c in self.runtime.clients.values() if c.user_id == author), None
        )
        if online is not None:
            return self.runtime.client_has_permission(online, "item.rules")
        return bool(author) and self.runtime.auth_service.has_permission(
            author, "item.rules"
        )

    def _admit(self, item: WorldItem, rule: dict[str, Any]) -> str | None:
        now = self.now_ms()
        key = (item.id, rule["id"])
        if now - self._cooldowns.get(key, -(10**15)) < rule.get("cooldownMs", 0):
            return "the rule is cooling down."
        firings = self._firings.setdefault(item.id, deque())
        while firings and now - firings[0] >= ITEM_BUDGET_WINDOW_MS:
            firings.popleft()
        if len(firings) >= ITEM_BUDGET:
            return f"the item ran {ITEM_BUDGET} rules in the last 10 seconds."
        firings.append(now)
        self._cooldowns[key] = now
        return None

    async def _run(self, ctx: RuleContext, testing: bool) -> list[str]:
        trace: list[str] = []
        conditions = [
            (RULE_KINDS[part["kind"]], part) for part in ctx.rule["conditions"]
        ]
        for kind, part in conditions:
            args = part.get("args", {})
            label = ("not " if part.get("negate") else "") + kind.describe(args)
            if kind.needs_actor and ctx.actor is None:
                trace.append(f"Stopped at {label}: no person caused this.")
                return trace
            if testing and kind.kind == "chance":
                trace.append(f"{label}: passed (chance is skipped in a test).")
                continue
            if kind.check is None:
                return trace
            holds = kind.check(ctx, args)
            if holds == bool(part.get("negate")):
                trace.append(f"Stopped at {label}: failed.")
                return trace
            trace.append(f"{label}: passed.")
        for part in ctx.rule["actions"]:
            kind = RULE_KINDS[part["kind"]]
            args = part.get("args", {})
            if kind.needs_actor and ctx.actor is None:
                trace.append(f"{kind.describe(args)}: skipped, no person.")
                continue
            if kind.run is not None:
                await kind.run(ctx, args)
                trace.append(f"{kind.describe(args)}: done.")
        if not testing:
            for kind, part in conditions:
                if kind.commit is not None and not part.get("negate"):
                    kind.commit(ctx, part.get("args", {}))
        if not ctx.rule["actions"]:
            trace.append("No actions to run.")
        return trace

    # Reporting

    def issues(self) -> list[str]:
        """Describe stored rules the engine cannot run, for World issues."""
        found: list[str] = []
        for item in sorted(self.items(), key=lambda i: (i.title.casefold(), i.id)):
            for index, rule in enumerate(item.params.get("rules", []), start=1):
                for part in (rule["when"], *rule["conditions"], *rule["actions"]):
                    if part["kind"] not in RULE_KINDS:
                        found.append(
                            f"{item.title}, rule {index}: kind '{part['kind']}' is not available."
                        )
                    elif part["kind"] in {"variable", "set_variable"}:
                        name = part.get("args", {}).get("name", "")
                        if self.declaration(item, name) is None:
                            found.append(
                                f"{item.title}, rule {index}: variable '{name}' is not declared."
                            )
        return found
