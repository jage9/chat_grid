"""Bring items saved before rules took over their uses up to date.

The wheel and dice item types were retired once rules could do their work.
A world saved before then still holds records of those types; they load as
the matching preset, keeping their wording, sounds, choices and any rules
their builders added. Signs become the Sign preset with their text in its
shown text variable. Widgets used to switch on and off by themselves; they
now do it through a Switch rule, which older saved widgets gain here.
Remove this module once no such saves remain.
"""

from __future__ import annotations

from copy import deepcopy
from typing import Any

from .choice_list import join_choices
from .item_presets import ITEM_PRESETS
from .item_rules.model import validate_rules, validate_variables
from .protocol_models.items import PersistedWorldItem

# Settings both old types and the widget understand, kept as they were.
_KEPT = ("description", "useTextScope", "rules", "ruleVariables", "tags")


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
    elif record.type == "widget" and _switched_by_itself(record.params):
        params = _widget(record.params)
    elif "rules" in record.params or "ruleVariables" in record.params:
        params = deepcopy(record.params)
    else:
        return record
    # Validated rules run and open in the editor; raw ones stop both.
    params["rules"] = validate_rules(params.get("rules", []))
    params["ruleVariables"] = validate_variables(params.get("ruleVariables", []))
    new_type = "widget" if record.type in {"wheel", "dice", "sign"} else record.type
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
    for key in ("useTextSelf", "useTextOthers", "useSound"):
        if key in old:
            params[key] = old[key]
    result = str(old.get("resultText", "{result}"))
    for action in params["rules"][0]["actions"]:
        if action["kind"] == "say":
            action["args"]["text"] = result
    return params


def _dice(old: dict[str, Any]) -> dict[str, Any]:
    params = _base("dice", old)
    for entry in params["ruleVariables"][:2]:
        if entry["name"] in old:
            entry["initial"] = old[entry["name"]]
    # The old dice read the roll in their use text, which runs before rules now.
    says = [a for a in params["rules"][0]["actions"] if a["kind"] == "say"]
    for action, key in zip(says, ("useTextSelf", "useTextOthers")):
        if key in old:
            action["args"]["text"] = old[key]
    if "useSound" in old:
        params["useSound"] = old["useSound"]
    return params


def _switched_by_itself(params: dict[str, Any]) -> bool:
    # Widgets saved with the old Switch when used setting carry it. Older ones
    # read their on/off result in their use text; a rule-switched widget's use
    # has no result, so its own use text has no reason to.
    texts = (str(params.get(key, "")) for key in ("useTextSelf", "useTextOthers"))
    return "switchOnUse" in params or any("{result}" in text for text in texts)


def _widget(old: dict[str, Any]) -> dict[str, Any]:
    params = deepcopy(old)
    # Without this a widget saved before rules would gain the Switch rule default.
    params.setdefault("rules", [])
    if params.pop("switchOnUse", True) is False:
        return params
    rule = deepcopy(ITEM_PRESETS["switch"]["params"]["rules"][0])
    says = [part for part in rule["actions"] if part["kind"] == "say"]
    for action, key in zip(says, ("useTextSelf", "useTextOthers")):
        if key in old:
            action["args"]["text"] = old[key]
        params[key] = ""
    params["rules"] = [rule, *params.get("rules", [])]
    return params


def _sign(old: dict[str, Any]) -> dict[str, Any]:
    params = _base("sign", old)
    params["ruleVariables"][0]["initial"] = str(old.get("text", ""))
    return params
