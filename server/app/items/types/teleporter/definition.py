"""Teleporter item static metadata and defaults."""

from __future__ import annotations

LABEL = "teleporter"
TOOLTIP = "Send yourself to a configured grid destination."
EDITABLE_PROPERTIES: tuple[str, ...] = ("title", "description", "destination")

CAPABILITIES: tuple[str, ...] = ("editable", "deletable", "usable")
USE_SOUND: str | None = None
EMIT_SOUND: str | None = "/sounds/whirr.ogg"
USE_COOLDOWN_MS = 1000
EMIT_RANGE = 5
DIRECTIONAL = False
DEFAULT_TITLE = "Teleporter"

PROPERTY_METADATA: dict[str, dict[str, object]] = {
    "title": {
        "valueType": "text",
        "tooltip": "Display name spoken and shown for this item.",
        "maxLength": 80,
    },
}
