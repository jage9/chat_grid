"""Teleporter item static metadata and defaults."""

from __future__ import annotations

from ....coordinates import COORDINATE_TEXT_MAX_LENGTH as MAX_DESTINATION_LENGTH

LABEL = "teleporter"
TOOLTIP = "Send yourself to a configured grid destination."
EDITABLE_PROPERTIES: tuple[str, ...] = ("title", "destination")
CAPABILITIES: tuple[str, ...] = ("editable", "deletable", "usable")
USE_SOUND: str | None = None
EMIT_SOUND: str | None = "/sounds/whirr.ogg"
USE_COOLDOWN_MS = 1000
EMIT_RANGE = 5
DIRECTIONAL = False
DEFAULT_TITLE = "Teleporter"
DEFAULT_DESTINATION = "0, 0, 0"
DEFAULT_PARAMS: dict = {"destination": DEFAULT_DESTINATION}
PARAM_KEYS: tuple[str, ...] = ("destination",)

PROPERTY_METADATA: dict[str, dict[str, object]] = {
    "title": {
        "valueType": "text",
        "tooltip": "Display name spoken and shown for this item.",
        "maxLength": 80,
    },
    "destination": {
        "valueType": "coordinates",
        "label": "Destination",
        "tooltip": "Edit signed X, Y and Z coordinates, then save them together.",
        "maxLength": MAX_DESTINATION_LENGTH,
    },
}
