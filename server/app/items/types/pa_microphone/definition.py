"""PA microphone static metadata and defaults.

A switched-on microphone picks up everyone within its sensitivity distance and
plays them on a PA channel, or evenly throughout a region. Any item whose
emitted sound is that channel is a speaker for it. Switching it and telling
people they are on the PA are its default rules, so builders can change them.
"""

from __future__ import annotations

from typing import Any

from ....item_rules.model import validate_rules

LABEL = "PA microphone"
TOOLTIP = (
    "Picks up people near it while enabled, and plays them on a PA channel's "
    "speakers or throughout a region."
)
EDITABLE_PROPERTIES: tuple[str, ...] = (
    "title",
    "description",
    "enabled",
    "paMode",
    "paChannel",
    "paRegion",
    "paOutside",
    "paSensitivity",
    "paVolume",
)
CAPABILITIES: tuple[str, ...] = ("editable", "carryable", "deletable", "usable")
USE_SOUND: str | None = None
EMIT_SOUND: str | None = None
USE_COOLDOWN_MS = 500
EMIT_RANGE = 10
DIRECTIONAL = False
DEFAULT_TITLE = "PA microphone"

MODES: tuple[str, ...] = ("channel", "this region", "named region")
# Where a this-region microphone plays while it stands outside every named region.
OUTSIDE_OPTIONS: tuple[str, ...] = ("this floor", "everywhere", "nowhere")


def _say(text: str, who: str = "actor", where: str = "nearby") -> dict[str, Any]:
    return {"kind": "say", "args": {"text": text, "who": who, "where": where}}


def _preset(rule_id: str, trigger: str, *actions: dict[str, Any]) -> dict[str, Any]:
    return {
        "id": rule_id,
        "enabled": True,
        "when": {"kind": trigger},
        "conditions": [],
        "actions": list(actions),
        "cooldownMs": 0,
        "authorId": "preset",
    }


# Using the microphone switches it; the PA system fires the other two as people
# go on and off it, filling {result} with where it plays.
DEFAULT_RULES: list[dict[str, Any]] = [
    _preset(
        "switch",
        "used",
        {"kind": "switch_setting", "args": {"setting": "enabled", "state": "flip"}},
        _say("You turn {result} {item}."),
        _say("{actor} turns {result} {item}.", who="others"),
    ),
    _preset("on_pa", "pa_picked_up", _say("You're on the PA through {item}.")),
    _preset("off_pa", "pa_released", _say("You're off the PA through {item}.")),
]
MIN_SENSITIVITY = 1
MAX_SENSITIVITY = 20
DEFAULT_PARAMS: dict = {
    # Off until someone switches it on, so placing a microphone never broadcasts.
    "enabled": False,
    "paMode": "channel",
    "paChannel": "",
    "paRegion": "",
    "paOutside": "this floor",
    "paSensitivity": 3,
    "paVolume": 100,
}
PARAM_KEYS: tuple[str, ...] = tuple(DEFAULT_PARAMS)
DEFAULT_PARAMS["rules"] = validate_rules(DEFAULT_RULES)

PROPERTY_METADATA: dict[str, dict[str, object]] = {
    "title": {
        "valueType": "text",
        "tooltip": "Display name spoken and shown for this item.",
        "maxLength": 80,
    },
    "enabled": {
        "label": "Enabled",
        "valueType": "boolean",
        "tooltip": (
            "While enabled, everyone within the sensitivity distance is heard "
            "through the PA. Using the microphone switches it."
        ),
    },
    "paMode": {
        "label": "Plays to",
        "valueType": "list",
        "options": list(MODES),
        "tooltip": (
            "Where the people picked up are heard. Channel plays from every item "
            "whose emitted sound is the chosen PA channel. This region plays "
            "evenly to everyone in the smallest named region around the "
            "microphone; Outside named regions says what happens elsewhere. "
            "Named region plays evenly to everyone in the region "
            "named below, wherever it is."
        ),
    },
    "paChannel": {
        "label": "PA channel",
        "valueType": "sound",
        "soundPurpose": "pa",
        "tooltip": (
            "The PA channel to play on. Add one from the Link list; then choose "
            "it as the emitted sound of any item that should be a speaker."
        ),
        "maxLength": 2048,
        "visibleWhen": {"paMode": "channel"},
    },
    "paRegion": {
        "label": "Region",
        "valueType": "text",
        "tooltip": "The name of the named region to play throughout.",
        "maxLength": 100,
        "visibleWhen": {"paMode": "named region"},
    },
    "paOutside": {
        "label": "Outside named regions",
        "valueType": "list",
        "options": list(OUTSIDE_OPTIONS),
        "tooltip": (
            "Where the microphone plays while it is outside every named region. "
            "This floor plays to everyone on its floor, everywhere plays to the "
            "whole grid, and nowhere keeps it silent, so it only works inside "
            "named regions."
        ),
        "visibleWhen": {"paMode": "this region"},
    },
    "paSensitivity": {
        "label": "Sensitivity distance",
        "valueType": "number",
        "range": {"min": MIN_SENSITIVITY, "max": MAX_SENSITIVITY, "step": 1},
        "tooltip": (
            "How far away, in squares, the microphone hears someone. Right at the "
            "microphone is full volume, fading smoothly to faint at this distance."
        ),
    },
    "paVolume": {
        "label": "Volume",
        "valueType": "number",
        "range": {"min": 0, "max": 100, "step": 1},
        "tooltip": "How loud the PA plays the people it picks up, as a percent.",
    },
}
