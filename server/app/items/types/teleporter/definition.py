"""Teleporter item static metadata and defaults."""

from __future__ import annotations

from ....models import COORDINATE_LIMIT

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
MAX_DESTINATION_LENGTH = 100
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
        "tooltip": "Edit the complete X, Y, Z destination or its individual axes, then save together.",
        "range": {"min": -COORDINATE_LIMIT, "max": COORDINATE_LIMIT, "step": 1},
        "maxLength": MAX_DESTINATION_LENGTH,
    },
}
