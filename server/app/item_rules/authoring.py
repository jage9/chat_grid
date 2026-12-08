"""Read, change, test and watch an item's rules on behalf of an author.

Each change rechecks permission and the item's revision against the live
item, so a rule list opened before another edit is refused instead of
overwriting it.
"""

from __future__ import annotations

from copy import deepcopy
from typing import TYPE_CHECKING, Any

from ..item_type_handlers import get_item_type_handler
from ..item_mutations import AuthoredSnapshot, commit_item_mutation
from ..protocol_models.items import (
    ItemRulesAuthoringPacket,
    ItemRulesAuthoringResultPacket,
    RuleKindInfo,
    RuleSummary,
    RuleVariableInfo,
)
from .model import validate_rules, validate_variables, variable_row
from .registry import RULE_KINDS

if TYPE_CHECKING:
    from ..client import ClientConnection
    from ..item_runtime import ItemRuntime
    from ..protocol_models.items import WorldItem

CHANGES = {"save", "delete", "move", "variables"}


def summarize(rule: dict[str, Any]) -> str:
    """Read a rule as one sentence built from each part's description."""

    def text(part: dict[str, Any]) -> str:
        kind = RULE_KINDS.get(part["kind"])
        if kind is None:
            return f"unavailable {part['kind']}"
        described = kind.describe(part.get("args", {}))
        return f"not {described}" if part.get("negate") else described

    sentence = f"When {text(rule['when']).removeprefix('When ')}"
    if rule["conditions"]:
        sentence += ", if " + " and ".join(text(p) for p in rule["conditions"])
    actions = ", then ".join(text(p) for p in rule["actions"]) or "do nothing"
    sentence += f", {actions}"
    return sentence if sentence.endswith((".", "!", "?")) else sentence + "."


def kind_catalog() -> list[RuleKindInfo]:
    """Describe every available kind for the editor."""
    return [
        RuleKindInfo(
            kind=kind.kind,
            role=kind.role,
            label=kind.label,
            help=kind.help,
            fields=[dict(row) for row in kind.fields],
        )
        for kind in RULE_KINDS.values()
    ]


class ItemRulesAuthoring:
    """Handle `item_rules_authoring` packets for the item runtime."""

    def __init__(self, runtime: ItemRuntime) -> None:
        self.runtime = runtime

    def permission_error(self, client: ClientConnection, item: WorldItem) -> str | None:
        """Return why this client may not author rules on the item, or None."""
        if "rules" not in item.params:
            return "This item has no rules."
        if not self.runtime.client_has_permission(client, "item.rules"):
            return "You do not have permission to edit item rules."
        if not self.runtime._item_permission(client, item, "edit"):
            return "You do not have permission to edit this item."
        return None

    async def handle(
        self, client: ClientConnection, packet: ItemRulesAuthoringPacket
    ) -> None:
        """Apply one authoring request and answer with the item's current rules."""
        item = self.runtime.items.get(packet.itemId)
        error = (
            "Item not found." if item is None else self.permission_error(client, item)
        )
        trace = None
        if item is not None and error is None:
            if packet.action in CHANGES and packet.expectedRevision != str(
                item.version
            ):
                error = "Item changed. Review and retry."
            else:
                try:
                    trace = await self._apply(client, item, packet)
                except ValueError as exc:
                    error = str(exc)
        result = ItemRulesAuthoringResultPacket(
            action=packet.action,
            requestId=packet.requestId,
            ok=error is None,
            message=error or "",
            itemId=packet.itemId,
            trace=trace,
        )
        if item is not None and self.permission_error(client, item) is None:
            result = result.model_copy(update=self._projection(client, item))
        await self.runtime.delivery.send(client, result)

    async def _apply(
        self,
        client: ClientConnection,
        item: WorldItem,
        packet: ItemRulesAuthoringPacket,
    ) -> list[str] | None:
        rules = deepcopy(item.params["rules"])
        index = next(
            (i for i, rule in enumerate(rules) if rule["id"] == packet.ruleId), None
        )
        if packet.action in {"delete", "move", "test"} and index is None:
            raise ValueError("That rule no longer exists.")
        match packet.action:
            case "inspect":
                return None
            case "watch":
                client.rule_watch = item.id if packet.watch else None
                return None
            case "test":
                assert index is not None  # nosec B101 - checked above
                return await self.runtime.rules.run_rule(
                    item, rules[index], client, testing=True
                )
            case "reset":
                item.ruleState = {}
                for other in self.runtime.clients.values():
                    other.rule_visits = {
                        pair for pair in other.rule_visits if pair[0] != item.id
                    }
                self.runtime.request_state_save()
                return None
            case "save":
                if packet.rule is None:
                    raise ValueError("Choose a rule to save.")
                rule = {**packet.rule, "authorId": client.user_id or client.id}
                existing = next(
                    (i for i, r in enumerate(rules) if r["id"] == rule.get("id")), None
                )
                if existing is None:
                    rules.append(rule)
                else:
                    rules[existing] = rule
                self._commit(client, item, {"rules": validate_rules(rules)})
            case "delete":
                assert index is not None  # nosec B101 - checked above
                del rules[index]
                self._commit(client, item, {"rules": rules})
            case "move":
                assert index is not None  # nosec B101 - checked above
                target = index - 1 if packet.direction == "up" else index + 1
                if not 0 <= target < len(rules):
                    raise ValueError("The rule cannot move further.")
                rules.insert(target, rules.pop(index))
                self._commit(client, item, {"rules": rules})
            case "variables":
                self._commit(
                    client,
                    item,
                    {"ruleVariables": validate_variables(packet.variables or [])},
                )
        await self.runtime.broadcast_item(item)
        return None

    def _commit(
        self, client: ClientConnection, item: WorldItem, params: dict[str, Any]
    ) -> None:
        handler = get_item_type_handler(item.type)
        before = AuthoredSnapshot.capture(item)
        candidate = item.model_copy(update={"params": {**item.params, **params}})
        item.params = handler.validate_update(candidate, candidate.params)
        commit_item_mutation(
            item,
            before,
            now_ms=self.runtime.item_service.now_ms(),
            actor=self.runtime._item_updated_actor(client),
            force_revision=True,
        )
        self.runtime.request_state_save()

    def _projection(self, client: ClientConnection, item: WorldItem) -> dict[str, Any]:
        current = self.runtime.rules.variables(item)
        return {
            "revision": str(item.version),
            "rules": [
                RuleSummary(
                    id=rule["id"],
                    enabled=rule["enabled"],
                    summary=summarize(rule),
                    rule=rule,
                )
                for rule in item.params["rules"]
            ],
            "variables": [
                RuleVariableInfo(
                    declaration=declaration,
                    field=variable_row(declaration),
                    value=current[declaration["name"]],
                )
                for declaration in item.params["ruleVariables"]
            ],
            "kinds": kind_catalog(),
            "watching": client.rule_watch == item.id,
        }
