"""Bring items saved before rules took over their uses up to date.

The wheel and dice item types were retired once rules could do their work.
A world saved before then still holds records of those types; they load as
the matching preset, keeping their wording, sounds, choices and any rules
their builders added. Signs become the Sign preset with their text in its
shown text variable. Radios used to switch themselves and announce it with
use text; they gain the Switch rule here, worded as their use text was and
announced to the whole grid unless kept to a region. Teleporters become the
Teleporter preset, with their destination in its shown variable. Say
actions saved with one `to` audience get the matching Who and Where. Every
other record with rules has them validated here. Remove the conversions
once no such saves remain.
"""

from __future__ import annotations

from copy import deepcopy
from typing import Any

from .choice_list import join_choices
from .item_presets import ITEM_PRESETS
from .item_rules.model import validate_rules, validate_variables
from .protocol_models.items import PersistedWorldItem

# Settings both old types and the widget understand, kept as they were.
_KEPT = ("description", "rules", "ruleVariables", "tags")


def upgrade_legacy_item(record: PersistedWorldItem) -> PersistedWorldItem:
    """Return the record as a widget preset when it is a saved wheel or dice.

    Every record's rules and variables are stored as an edit would store them,
    which also repairs wheels and dice an earlier conversion saved unvalidated.
    """
    if record.type == "wheel":
        params = _wheel(record.params)
    elif record.type == "dice":
        params = _dice(record.params)
    elif record.type == "sign":
        params = _sign(record.params)
    elif record.type == "teleporter":
        params = _teleporter(record.params)
    elif record.type == "radio_station" and "useTextSelf" in record.params:
        params = _radio(record.params)
    elif "rules" in record.params or "ruleVariables" in record.params:
        params = deepcopy(record.params)
        if record.type == "radio_station":
            _radio_switch_to_grid(params.get("rules"))
        if record.type == "widget":
            _update_preset_rules(params)
    else:
        return record
    _say_audiences(params.get("rules", []), str(record.params.get("useTextScope", "")))
    _compare_operands(params.get("rules", []))
    # Validated rules run and open in the editor; raw ones stop both.
    params["rules"] = validate_rules(params.get("rules", []))
    params["ruleVariables"] = validate_variables(
        params.get("ruleVariables", []), legacy=True
    )
    new_type = (
        "widget"
        if record.type in {"wheel", "dice", "sign", "teleporter"}
        else record.type
    )
    return record.model_copy(update={"type": new_type, "params": params})


def _base(preset_id: str, old: dict[str, Any]) -> dict[str, Any]:
    params = deepcopy(ITEM_PRESETS[preset_id]["params"])
    kept = {key: deepcopy(old[key]) for key in _KEPT if key in old}
    own_rules, own_variables = params.pop("rules"), params.pop("ruleVariables")
    params.update(kept)
    names = {entry.get("name") for entry in kept.get("ruleVariables", [])}
    params["ruleVariables"] = [
        *(entry for entry in own_variables if entry["name"] not in names),
        *kept.get("ruleVariables", []),
    ]
    params["rules"] = [*own_rules, *kept.get("rules", [])]
    return params


def _wheel(old: dict[str, Any]) -> dict[str, Any]:
    params = _base("wheel", old)
    spaces = old.get("spaces", "yes, no")
    if isinstance(spaces, list):
        spaces = join_choices([str(space) for space in spaces])
    params["ruleVariables"][0]["initial"] = str(spaces)
    if "useSound" in old:
        params["useSound"] = old["useSound"]
    # The preset announces the spin, then the result, each to the user and others.
    says = [a for a in params["rules"][0]["actions"] if a["kind"] == "say"]
    result = old.get("resultText", "{result}")
    texts = (old.get("useTextSelf"), old.get("useTextOthers"), result, result)
    for action, text in zip(says, texts):
        if text is not None:
            action["args"]["text"] = str(text)
    return params


def _dice(old: dict[str, Any]) -> dict[str, Any]:
    params = _base("dice", old)
    for entry in params["ruleVariables"][:2]:
        if entry["name"] in old:
            entry["initial"] = old[entry["name"]]
    # The old dice read the roll in their use text, so that text becomes the
    # result said after rolling, without the preset's announcement before it.
    actions = params["rules"][0]["actions"]
    if "useTextSelf" in old or "useTextOthers" in old:
        first_roll = next(i for i, a in enumerate(actions) if a["kind"] == "roll")
        actions[:] = [a for a in actions[:first_roll] if a["kind"] != "say"] + actions[
            first_roll:
        ]
    says = [a for a in actions if a["kind"] == "say"][-2:]
    for action, key in zip(says, ("useTextSelf", "useTextOthers")):
        if key in old:
            action["args"]["text"] = old[key]
    if "useSound" in old:
        params["useSound"] = old["useSound"]
    return params


def _teleporter(old: dict[str, Any]) -> dict[str, Any]:
    from .items.types.widget.definition import PARAM_KEYS

    params = _base("teleporter", old)
    params.update({key: deepcopy(old[key]) for key in PARAM_KEYS if key in old})
    params["ruleVariables"][0]["initial"] = str(old.get("destination", "0, 0, 0"))
    # Old teleporters faded; only new ones travel.
    params["rules"][0]["actions"][0]["args"]["style"] = "fade"
    # Use text becomes the rule's wording; others hear it across the grid, as
    # before, unless it was kept to a region.
    says = [a for a in params["rules"][0]["actions"] if a["kind"] == "say"]
    for action, key in zip(says, ("useTextSelf", "useTextOthers")):
        if old.get(key):
            action["args"]["text"] = str(old[key])
    if old.get("useTextScope") == "region":
        says[1]["args"]["where"] = "region"
    return params


def _sign(old: dict[str, Any]) -> dict[str, Any]:
    params = _base("sign", old)
    params["ruleVariables"][0]["initial"] = str(old.get("text", ""))
    return params


def _say_audiences(rules: object, use_text_scope: str) -> None:
    """Give each Say saved with a `to` audience the same readers as Who and Where."""
    if not isinstance(rules, list):
        return
    # Others reached wherever the item's own use text did.
    others = {"region": "region", "everyone": "grid"}.get(use_text_scope, "nearby")
    audiences = {
        "actor": ("actor", "nearby"),
        "others": ("others", others),
        "nearby": ("everyone", "nearby"),
        "region": ("everyone", "region"),
        "everyone": ("everyone", "grid"),
    }
    for entry in rules:
        actions = entry.get("actions") if isinstance(entry, dict) else None
        for part in actions if isinstance(actions, list) else []:
            args = part.get("args") if isinstance(part, dict) else None
            if part.get("kind") == "say" and isinstance(args, dict) and "to" in args:
                args["who"], args["where"] = audiences.get(
                    args.pop("to"), ("everyone", "nearby")
                )


def _compare_operands(rules: object) -> None:
    """Give each Compare saved with Variable or Value mode its two operand fields.

    Variable mode, and the oldest Compare with only a name, becomes `{var:name}`
    compared automatically by that variable's type; Value mode keeps its
    subject and its Text or Number choice. Temporary, with the rest of this
    module (#367).
    """
    if not isinstance(rules, list):
        return
    for entry in rules:
        if not isinstance(entry, dict):
            continue
        parts = list(entry.get("conditions") or [])
        for action in entry.get("actions") or []:
            if isinstance(action, dict):
                parts += action.get("conditions") or []
        for part in parts:
            args = part.get("args") if isinstance(part, dict) else None
            if part.get("kind") != "variable" or not isinstance(args, dict):
                continue
            if "operand" not in args and "name" not in args:
                continue
            operand = args.pop("operand", "variable")
            name = args.pop("name", "")
            if operand == "variable":
                args["subject"] = f"{{var:{name}}}"
                args["compare_as"] = "automatic"


# Waits the spin presets started with, by the wording of their result.
_SPIN_WAITS = {
    "It lands on {result}.": (1, 2000),
    "The 8-ball says: {result}": (2, None),
}


def _update_preset_rules(params: dict[str, Any]) -> None:
    """Bring a widget's unedited spin or roll rule up to its preset's current form.

    Wheels the first conversion saved kept their spin wording in widget use
    text, which widgets no longer read; it moves into the rule. Spin and roll
    rules take the presets' current waits, and coins their two second cooldown.
    Each change happens once: the use text is removed and the wait changes.
    """
    rules = params.get("rules")
    if not isinstance(rules, list) or not rules or not isinstance(rules[0], dict):
        return
    rule = rules[0]
    actions = rule.get("actions")
    if rule.get("authorId") != "preset" or not isinstance(actions, list):
        return
    kinds = [part.get("kind") if isinstance(part, dict) else None for part in actions]
    if rule.get("id") == "spin" and kinds[:1] == ["wait"]:
        wheel = ITEM_PRESETS["wheel"]["params"]["rules"][0]["actions"]
        self_text = params.pop("useTextSelf", None) or wheel[0]["args"]["text"]
        others_text = params.pop("useTextOthers", None) or wheel[1]["args"]["text"]
        params.pop("useTextScope", None)
        actions[:0] = [
            {"kind": "say", "args": {"text": self_text, "who": "actor"}},
            {"kind": "say", "args": {"text": others_text, "to": "others"}},
        ]
    if rule.get("id") == "spin":
        texts = {part.get("args", {}).get("text") for part in actions}
        for result, (seconds, cooldown) in _SPIN_WAITS.items():
            waits = [part for part in actions if part.get("kind") == "wait"]
            if result in texts and waits and waits[0]["args"].get("seconds") == 3:
                waits[0]["args"]["seconds"] = seconds
                if cooldown is not None:
                    params["useCooldownMs"] = cooldown
    if rule.get("id") == "roll" and kinds[:1] == ["roll"] and "wait" not in kinds:
        actions.insert(1, {"kind": "wait", "args": {"seconds": 0.5}})


def _radio_switch_to_grid(rules: object) -> None:
    """Send an unedited converted radio's announcement to the grid again.

    An earlier conversion kept saved radios' default nearby scope. A builder's
    saved edit stamps the rule with their id, so their own choice stays.
    """
    for entry in rules if isinstance(rules, list) else []:
        if not isinstance(entry, dict) or entry.get("authorId") != "preset":
            continue
        if entry.get("id") != "switch":
            continue
        for part in entry.get("actions", []):
            args = part.get("args") if isinstance(part, dict) else None
            if (
                part.get("kind") == "say"
                and isinstance(args, dict)
                and args.get("who") == "others"
                and args.get("where") == "nearby"
            ):
                args["where"] = "grid"


def _radio(old: dict[str, Any]) -> dict[str, Any]:
    from .items.types.radio_station.definition import SWITCH_RULE

    params = deepcopy(old)
    rule = deepcopy(SWITCH_RULE)
    scope = str(params.pop("useTextScope", "everyone"))
    says = [part for part in rule["actions"] if part["kind"] == "say"]
    for action, key in zip(says, ("useTextSelf", "useTextOthers")):
        text = params.pop(key, None)
        if text is not None:
            action["args"]["text"] = str(text)
    # Radio use text reached the whole grid unless it was kept to a region.
    says[1]["args"]["where"] = "region" if scope == "region" else "grid"
    params["rules"] = [rule, *params.get("rules", [])]
    return params
