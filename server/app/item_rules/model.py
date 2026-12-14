"""Validate stored rules and typed variables, and convert values between them."""

from __future__ import annotations

import re
from collections.abc import Iterator, Mapping
from typing import TYPE_CHECKING, Any

from ..choice_list import split_choices
from ..property_controls import field_visible, validate_field_value
from .registry import MAX_LABEL, RULE_KINDS

if TYPE_CHECKING:
    from ..protocol_models.items import WorldItem

# Rules that came with a preset, until someone saves an edit and becomes their author.
PRESET_AUTHOR = "preset"
MAX_RULES = 50
MAX_CONDITIONS = 20
MAX_ACTIONS = 500
MAX_ACTION_CONDITIONS = 5
MAX_VARIABLES = 16
MAX_TEXT_VALUE = 80
# Text variables can hold a whole list of choices, such as a wheel's spaces.
MAX_TEXT_VARIABLE = 4000
MAX_COOLDOWN_MS = 3_600_000
VARIABLE_TYPES = ("number", "text", "boolean", "list")
_NAME = re.compile(r"^[A-Za-z][A-Za-z0-9_]{0,31}$")
_TRUE = {"on", "true", "yes", "1"}
_FALSE = {"off", "false", "no", "0"}


def format_variable(value: object) -> str:
    """Use the same text for a variable in a rule and its preview."""
    if isinstance(value, bool):
        return "on" if value else "off"
    if isinstance(value, float) and value.is_integer():
        return str(int(value))
    return str(value)


def variable_row(declaration: dict[str, Any]) -> dict[str, Any]:
    """Describe a declared variable as ordinary property metadata."""
    kind = declaration["valueType"]
    row: dict[str, Any] = {"id": declaration["name"], "valueType": kind}
    if kind == "number":
        row["range"] = {
            "min": declaration.get("min", -1_000_000),
            "max": declaration.get("max", 1_000_000),
            "step": 1,
        }
    elif kind == "text":
        row["maxLength"] = MAX_TEXT_VARIABLE
    elif kind == "list":
        row["options"] = list(declaration.get("options", []))
    return row


def coerce(declaration: dict[str, Any], raw: object) -> object:
    """Turn a typed or written value into the variable's type, or raise ValueError."""
    kind = declaration["valueType"]
    value: object = raw
    if isinstance(raw, str):
        text = raw.strip()
        if kind == "number":
            try:
                number = float(text)
            except ValueError as exc:
                raise ValueError(f"{declaration['name']} needs a number.") from exc
            value = int(number) if number.is_integer() else number
        elif kind == "boolean":
            if text.lower() not in _TRUE | _FALSE:
                raise ValueError(f"{declaration['name']} needs on or off.")
            value = text.lower() in _TRUE
    validate_field_value(variable_row(declaration), value)
    return value


def current_values(item: WorldItem) -> dict[str, Any]:
    """Return each declared variable's current value."""
    stored = item.ruleState.get("vars", {})
    values: dict[str, Any] = {}
    for entry in item.params.get("ruleVariables", []):
        value = stored.get(entry["name"], entry["initial"])
        try:
            # A declaration can change type or choices after a value was stored.
            values[entry["name"]] = coerce(entry, value)
        except ValueError:
            values[entry["name"]] = entry["initial"]
    return values


def find_declaration(
    declarations: list[dict[str, Any]], name: str
) -> dict[str, Any] | None:
    """The variable `name` refers to, matched exactly, then without regard to capitals."""
    exact = next((entry for entry in declarations if entry["name"] == name), None)
    if exact is not None:
        return exact
    return next(
        (e for e in declarations if e["name"].casefold() == name.casefold()), None
    )


def case_collisions(declarations: list[dict[str, Any]]) -> list[tuple[str, str]]:
    """Pairs of declared names that differ only by capitals, in declaration order."""
    first: dict[str, str] = {}
    pairs = []
    for entry in declarations:
        key = entry["name"].casefold()
        if key in first:
            pairs.append((first[key], entry["name"]))
        else:
            first[key] = entry["name"]
    return pairs


def set_shown_variable(
    item: WorldItem, name: str, raw: object, *, starting_value: bool = True
) -> None:
    """Set a shown variable, optionally also changing its authored starting value."""
    declaration = find_declaration(item.params.get("ruleVariables", []), name)
    if declaration is None or not declaration.get("shown"):
        raise ValueError("This field is no longer editable.")
    name = declaration["name"]
    value = coerce(declaration, raw)
    if starting_value:
        item.params["ruleVariables"] = [
            {**entry, "initial": value} if entry is declaration else entry
            for entry in item.params["ruleVariables"]
        ]
    item.ruleState.setdefault("vars", {})[name] = value


def validate_options(options: object) -> list[str]:
    """Return a list variable's distinct choices, or raise ValueError naming the limit."""
    if isinstance(options, str):
        options = split_choices(options)
    if (
        not isinstance(options, list)
        or not 1 <= len(options) <= 100
        or any(not isinstance(option, str) or not option for option in options)
    ):
        raise ValueError("A list variable needs 1 to 100 options.")
    if any(len(option) > MAX_TEXT_VALUE for option in options):
        raise ValueError(f"Each choice holds up to {MAX_TEXT_VALUE} characters.")
    return list(dict.fromkeys(options))


def validate_variables(raw: object, *, legacy: bool = False) -> list[dict[str, Any]]:
    """Accept up to 16 uniquely named, typed variable declarations.

    Names may not differ only by capitals. `legacy` keeps such a pair saved
    before that rule, with both values, for World issues to report. It also
    keeps a saved name that ends in a line break.
    """
    if not isinstance(raw, list) or len(raw) > MAX_VARIABLES:
        raise ValueError(f"An item holds up to {MAX_VARIABLES} variables.")
    accepted: list[dict[str, Any]] = []
    named = _NAME.match if legacy else _NAME.fullmatch
    for entry in raw:
        if not isinstance(entry, dict) or not named(str(entry.get("name", ""))):
            raise ValueError(
                "Variable names start with a letter and use letters, digits or underscores."
            )
        if entry.get("valueType") not in VARIABLE_TYPES:
            raise ValueError("Variables are numbers, text, on/off or lists.")
        declaration = {"name": entry["name"], "valueType": entry["valueType"]}
        if entry["valueType"] == "list":
            declaration["options"] = validate_options(entry.get("options"))
        if entry["valueType"] == "number":
            for bound in ("min", "max"):
                if bound in entry:
                    declaration[bound] = entry[bound]
        default = {"number": 0, "text": "", "boolean": False}.get(
            entry["valueType"], declaration.get("options", [""])[0]
        )
        try:
            declaration["initial"] = coerce(declaration, entry.get("initial", default))
        except ValueError as exc:
            raise ValueError(
                f"Variable {declaration['name']}, Starting value. {exc}"
            ) from exc
        if entry.get("shown") is True:
            declaration["shown"] = True
        if any(other["name"] == declaration["name"] for other in accepted):
            raise ValueError(f"Variable {declaration['name']} is declared twice.")
        accepted.append(declaration)
    if not legacy:
        for first, second in case_collisions(accepted):
            raise ValueError(
                f"Variables {second} and {first} differ only by capitals. Rename one."
            )
    return accepted


def _part(raw: object, role: str) -> dict[str, Any]:
    if not isinstance(raw, dict) or not isinstance(raw.get("kind"), str):
        raise ValueError("Each rule part needs a kind.")
    kind = RULE_KINDS.get(raw["kind"])
    if kind is None:
        # Keep parts whose kind is unavailable; the engine skips and reports them.
        return dict(raw)
    if kind.role != role:
        raise ValueError(f"{kind.label} is not a {role}.")
    part: dict[str, Any] = {"kind": kind.kind}
    if kind.fields:
        try:
            part["args"] = kind.resolve(raw.get("args"))
        except ValueError as exc:
            raise ValueError(f"{kind.label}: {exc}") from exc
    if role == "condition" and raw.get("negate"):
        part["negate"] = True
    if role == "action" and (label := str(raw.get("label") or "").strip()):
        if len(label) > MAX_LABEL:
            raise ValueError(f"A label holds up to {MAX_LABEL} characters.")
        part["label"] = label
    if role == "action" and (conditions := raw.get("conditions")):
        # A flat list checked just before this action; conditions hold no conditions.
        if not isinstance(conditions, list) or len(conditions) > MAX_ACTION_CONDITIONS:
            raise ValueError(
                f"An action holds up to {MAX_ACTION_CONDITIONS} conditions."
            )
        part["conditions"] = [_part(entry, "condition") for entry in conditions]
    return part


def label_index(rule: Any, label: str) -> int | None:
    """The index of the action carrying `label`, compared without case, or None."""
    wanted = label.strip().casefold()
    return next(
        (
            index
            for index, action in enumerate(rule["actions"])
            if wanted and action.get("label", "").casefold() == wanted
        ),
        None,
    )


def rule_parts(rule: dict[str, Any]) -> list[dict[str, Any]]:
    """Every part of a stored rule: trigger, conditions, actions and their conditions."""
    return [
        rule["when"],
        *rule["conditions"],
        *rule["actions"],
        *(c for action in rule["actions"] for c in action.get("conditions", [])),
    ]


def remap_item_references(item: WorldItem, id_map: Mapping[str, str]) -> None:
    """Remap active rule item references in an independently copied item.

    Field metadata identifies item choices and their applicable modes. Defaults
    gate older saved rules too, without adding unrelated arguments to them.
    References outside the copy map and ordinary authored text stay intact.
    """
    for args, key in _item_reference_fields(item.params.get("rules", [])):
        target = args.get(key)
        if isinstance(target, str) and target in id_map:
            args[key] = id_map[target]


def active_item_references(item: WorldItem) -> set[str]:
    """Return explicit item ids in the selected modes of its authored rules."""
    return rule_item_references(item.params.get("rules", []))


def rule_item_references(rules: list[dict]) -> set[str]:
    """Find active explicit item references in authored rules."""
    return {
        target
        for args, key in _item_reference_fields(rules)
        if isinstance(target := args.get(key), str) and target
    }


def _item_reference_fields(rules: list[dict]) -> Iterator[tuple[dict, str]]:
    for rule in rules:
        for part in rule_parts(rule):
            kind = RULE_KINDS.get(part["kind"])
            if kind is None:
                continue
            args = part.get("args", {})
            values = kind.resolve(args)
            for field in kind.fields:
                if field.get("choicesFrom") != "items" or not field_visible(
                    values, field.get("visibleWhen", {})
                ):
                    continue
                yield args, field["id"]


def validate_rules(raw: object) -> list[dict[str, Any]]:
    """Normalize stored rules, enforcing limits and each known kind's fields."""
    if not isinstance(raw, list) or len(raw) > MAX_RULES:
        raise ValueError(f"An item holds up to {MAX_RULES} rules.")
    accepted: list[dict[str, Any]] = []
    for entry in raw:
        if not isinstance(entry, dict) or not isinstance(entry.get("id"), str):
            raise ValueError("Each rule needs an id.")
        conditions = entry.get("conditions", [])
        actions = entry.get("actions", [])
        if not isinstance(conditions, list) or len(conditions) > MAX_CONDITIONS:
            raise ValueError(f"A rule holds up to {MAX_CONDITIONS} conditions.")
        if not isinstance(actions, list) or len(actions) > MAX_ACTIONS:
            raise ValueError(f"A rule holds up to {MAX_ACTIONS} actions.")
        cooldown = entry.get("cooldownMs", 0)
        if (
            isinstance(cooldown, bool)
            or not isinstance(cooldown, int)
            or not 0 <= cooldown <= MAX_COOLDOWN_MS
        ):
            raise ValueError(
                "Rule cooldown must be between 0 and 3,600,000 milliseconds."
            )
        parts = [_part(part, "action") for part in actions]
        labels = [p["label"].casefold() for p in parts if "label" in p]
        if duplicate := next(
            (
                p["label"]
                for p in parts
                if "label" in p and labels.count(p["label"].casefold()) > 1
            ),
            None,
        ):
            raise ValueError(f"Label {duplicate} is used twice in one rule.")
        accepted.append(
            {
                "id": entry["id"][:64],
                "enabled": entry.get("enabled", True) is not False,
                "when": _part(entry.get("when"), "trigger"),
                "conditions": [_part(part, "condition") for part in conditions],
                "actions": parts,
                "cooldownMs": cooldown,
                "authorId": str(entry.get("authorId", "")),
            }
        )
    if len({rule["id"] for rule in accepted}) != len(accepted):
        raise ValueError("Rule ids must be unique.")
    return accepted
