"""Wheel item static metadata and defaults."""

from __future__ import annotations

LABEL = "wheel"
TOOLTIP = "Spin a wheel and announce the selected entry."
EDITABLE_PROPERTIES: tuple[str, ...] = ("title", "description", "spaces", "useSound")

CAPABILITIES: tuple[str, ...] = ("editable", "carryable", "deletable", "usable")
USE_SOUND = "sounds/spin.ogg"
EMIT_SOUND: str | None = None
USE_COOLDOWN_MS = 4000
EMIT_RANGE = 15
DIRECTIONAL = False
DEFAULT_TITLE = "wheel"
DEFAULT_PARAMS: dict = {"spaces": "yes, no", "useSound": "sounds/spin.ogg"}
PARAM_KEYS: tuple[str, ...] = ("spaces", "useSound")

PROPERTY_METADATA: dict[str, dict[str, object]] = {
    "title": {
        "valueType": "text",
        "tooltip": "Display name spoken and shown for this item.",
        "maxLength": 80,
    },
    "spaces": {
        "valueType": "text",
        "tooltip": 'Wheel spaces separated by commas. Put a space that contains a comma in double quotes. Example: yes, no, "maybe, later".',
        "maxLength": 4000,
    },
    "useSound": {
        "valueType": "sound",
        "tooltip": "Choose the sound played once when someone uses the wheel.",
        "maxLength": 2048,
    },
}
