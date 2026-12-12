"""Rule kind records and the registry that discovers them."""

from __future__ import annotations

import importlib
import pkgutil
from collections.abc import Awaitable, Callable, Iterable, Mapping
from dataclasses import dataclass, field
from typing import TYPE_CHECKING, Any, Literal

from ..property_controls import normalize_number, validate_field_value

if TYPE_CHECKING:
    from ..client import ClientConnection
    from ..protocol_models.items import WorldItem
    from .engine import RuleEngine

Role = Literal["trigger", "condition", "action"]
# An action's label, the name a Go to jumps to.
MAX_LABEL = 32
Args = dict[str, Any]


@dataclass(frozen=True)
class RuleSelection:
    """An accepted firing-local identity with its original eligibility criteria."""

    kind: Literal["item", "user"]
    id: str
    criteria: Mapping[str, Any]


@dataclass
class RuleContext:
    """One firing of one rule: the item, the person who caused it and named values."""

    engine: RuleEngine
    item: WorldItem
    rule: Mapping[str, Any]
    actor: ClientConnection | None
    values: dict[str, str] = field(default_factory=dict)
    # Awaits something, such as a delay or an answer, without holding the
    # world gate; set for owned firings.
    pause: Callable[[Awaitable[Any]], Awaitable[Any]] | None = None
    # Which of the rule's actions is running, so an action can keep its own state.
    step: int = 0
    # A label a Go to asked to run next; the engine resolves it.
    jump: str | None = None
    # Accepted Choose and Ask answers, which renew the unattended action budget.
    answers: int = 0
    selection: RuleSelection | None = None


@dataclass(frozen=True)
class RuleKind:
    """A trigger, condition or action offered to builders.

    `fields` are ordinary property metadata rows with an added `default`; they
    validate stored arguments and describe the editor controls. Conditions
    supply `check` and may supply `commit`, called after the rule's actions
    ran. Actions supply `run`. A trigger may supply `matches` to run only for
    some events, such as steps from one direction.
    """

    kind: str
    role: Role
    label: str
    help: str
    describe: Callable[[Args], str]
    fields: tuple[dict[str, Any], ...] = ()
    needs_actor: bool = False
    check: Callable[[RuleContext, Args], bool] | None = None
    commit: Callable[[RuleContext, Args], None] | None = None
    # Returns None once applied, or a short reason the action did nothing.
    run: Callable[[RuleContext, Args], Awaitable[str | None]] | None = None
    # A trigger whose arguments narrow the event, such as a direction.
    matches: Callable[[Args, Mapping[str, Any]], bool] | None = None
    # An action whose failure ends the rule, such as a teleport that cannot land.
    stops_rule: bool = False
    # The item types offered this kind, such as a trigger only a PA microphone
    # fires; empty offers it on every item.
    item_types: tuple[str, ...] = ()

    def resolve(self, raw: object) -> Args:
        """Validate stored arguments against this kind's fields, filling defaults."""
        supplied = raw if isinstance(raw, dict) else {}
        args: Args = {}
        for row in self.fields:
            value = normalize_number(
                row, supplied.get(row["id"], row.get("default")), clamp=True
            )
            validate_field_value(row, value)
            args[row["id"]] = value
        return args


def collect_kinds(entries: Iterable[object]) -> dict[str, RuleKind]:
    """Index rule kinds, rejecting duplicates, missing handlers and bad fields."""
    found: dict[str, RuleKind] = {}
    for kind in entries:
        if not isinstance(kind, RuleKind):
            raise TypeError("Rule kinds must be RuleKind records.")
        if kind.kind in found:
            raise ValueError(f"Duplicate rule kind: {kind.kind}")
        required = {"condition": kind.check, "action": kind.run}.get(kind.role, True)
        if required is None:
            raise ValueError(f"Rule kind {kind.kind} has no handler for its role.")
        for row in kind.fields:
            if not row.get("id") or "valueType" not in row:
                raise ValueError(f"Rule kind {kind.kind} has an incomplete field.")
            validate_field_value(row, row.get("default"))
        found[kind.kind] = kind
    return found


def _discover() -> dict[str, RuleKind]:
    from . import kinds

    modules = sorted(pkgutil.iter_modules(kinds.__path__), key=lambda m: m.name)
    return collect_kinds(
        kind
        for info in modules
        for kind in getattr(
            importlib.import_module(f"{kinds.__name__}.{info.name}"), "KINDS", ()
        )
    )


RULE_KINDS: dict[str, RuleKind] = _discover()
