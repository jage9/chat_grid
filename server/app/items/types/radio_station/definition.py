"""Radio item static metadata and defaults."""

from __future__ import annotations

from collections.abc import Mapping
from typing import Any
from ....item_rules.model import validate_rules
from ....item_types import LegacySoundLink


def _legacy_title(item: Mapping[str, Any]) -> str:
    return str(
        item.get("params", {}).get("stationName") or item.get("title") or "Radio source"
    )


LEGACY_SOUND_LINK = LegacySoundLink("emitSound", "radio", _legacy_title)
LABEL = "radio"
INSPECT_PROPERTIES = ("stationName", "nowPlaying")
TOOLTIP = "Play a recording, live station or playlist for nearby listeners."
EDITABLE_PROPERTIES: tuple[str, ...] = (
    "title",
    "description",
    "emitSound",
    "enabled",
    "emitVolume",
    "mediaChannel",
    "emitEffects",
    "facing",
    "emitRange",
)
CAPABILITIES: tuple[str, ...] = ("editable", "carryable", "deletable", "usable")
USE_SOUND: str | None = None
EMIT_SOUND: str | None = None
USE_COOLDOWN_MS = 1000
EMIT_RANGE = 10
DIRECTIONAL = True
DEFAULT_TITLE = "radio"
# Using a radio turns it on or off: the user hears it privately, the grid hears it.
SWITCH_RULE: dict[str, Any] = {
    "id": "switch",
    "enabled": True,
    "when": {"kind": "used"},
    "conditions": [],
    "actions": [
        {"kind": "switch_setting", "args": {"setting": "enabled", "state": "flip"}},
        {"kind": "say", "args": {"text": "You turn {result} {item}.", "who": "actor"}},
        {
            "kind": "say",
            "args": {
                "text": "{actor} turns {result} {item}.",
                "who": "others",
                "where": "grid",
            },
        },
    ],
    "cooldownMs": 0,
    "authorId": "preset",
}
DEFAULT_PARAMS: dict = {
    "emitSound": "",
    "enabled": True,
    "emitVolume": 50,
    "mediaChannel": "stereo",
    "emitEffects": [],
    "stationName": "",
    "nowPlaying": "",
    "facing": 0,
    "emitRange": 10,
    "rules": validate_rules([SWITCH_RULE]),
}
PARAM_KEYS: tuple[str, ...] = (
    "emitSound",
    "enabled",
    "emitVolume",
    "mediaChannel",
    "emitEffects",
    "stationName",
    "nowPlaying",
    "facing",
    "emitRange",
)

CHANNEL_OPTIONS: tuple[str, ...] = ("stereo", "mono", "left", "right")

PROPERTY_METADATA: dict[str, dict[str, object]] = {
    "title": {
        "valueType": "text",
        "tooltip": "Display name spoken and shown for this item.",
        "maxLength": 80,
    },
    "emitSound": {
        "valueType": "sound",
        "label": "Emitted sound",
        "tooltip": "Choose a recording, live station or playlist for this radio.",
        "maxLength": 2048,
    },
    "enabled": {
        "label": "Enabled",
        "valueType": "boolean",
        "tooltip": "Turns playback on or off for this radio.",
    },
    "emitVolume": {
        "label": "Volume",
        "valueType": "number",
        "tooltip": "Playback volume percent for this radio.",
        "range": {"min": 0, "max": 100, "step": 1},
    },
    "mediaChannel": {
        "valueType": "list",
        "tooltip": "Stereo keeps both channels, mono combines them, and left or right plays only that source channel.",
        "options": list(CHANNEL_OPTIONS),
    },
    "emitEffects": {
        "valueType": "effects",
        "label": "Effects",
        "tooltip": "Open the ordered effects applied to this emitted sound.",
        "visibleWhen": {"emitSound": "!"},
    },
    "stationName": {
        "valueType": "text",
        "tooltip": "Detected station name from stream metadata.",
    },
    "nowPlaying": {
        "valueType": "text",
        "tooltip": "Detected current track/title from stream metadata.",
    },
    "facing": {
        "valueType": "number",
        "tooltip": "Aim the radio audio when directional sound is enabled.",
        "range": {"min": 0, "max": 360, "step": 1},
        "visibleWhen": {"directional": True},
    },
    "emitRange": {
        "valueType": "number",
        "tooltip": "Maximum distance in squares for this radio's emitted audio.",
        "range": {"min": 5, "max": 20, "step": 1},
    },
}
INSTANCE_PARAMS = ("stationName", "nowPlaying")
