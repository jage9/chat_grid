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
        """Run every enabled rule on the item whose trigger matches."""
        for rule in list(item.params.get("rules", [])):
            if not rule.get("enabled", True) or rule["when"].get("kind") != trigger:
                continue
            parts = (rule["when"], *rule["conditions"], *rule["actions"])
            if any(part["kind"] not in RULE_KINDS for part in parts):
                continue
            if not self._admit(item, rule):
                continue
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
            await self._run(ctx)

    def _admit(self, item: WorldItem, rule: dict[str, Any]) -> bool:
        now = self.now_ms()
        key = (item.id, rule["id"])
        if now - self._cooldowns.get(key, -(10**15)) < rule.get("cooldownMs", 0):
            return False
        firings = self._firings.setdefault(item.id, deque())
        while firings and now - firings[0] >= ITEM_BUDGET_WINDOW_MS:
            firings.popleft()
        if len(firings) >= ITEM_BUDGET:
            return False
        firings.append(now)
        self._cooldowns[key] = now
        return True

    async def _run(self, ctx: RuleContext) -> None:
        conditions = [
            (RULE_KINDS[part["kind"]], part) for part in ctx.rule["conditions"]
        ]
        for kind, part in conditions:
            if kind.needs_actor and ctx.actor is None:
                return
            if kind.check is None:
                return
            holds = kind.check(ctx, part.get("args", {}))
            if holds == bool(part.get("negate")):
                return
        for part in ctx.rule["actions"]:
            kind = RULE_KINDS[part["kind"]]
            if kind.needs_actor and ctx.actor is None:
                continue
            if kind.run is not None:
                await kind.run(ctx, part.get("args", {}))
        for kind, part in conditions:
            if kind.commit is not None and not part.get("negate"):
                kind.commit(ctx, part.get("args", {}))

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
