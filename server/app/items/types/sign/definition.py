"""Sign item metadata and defaults."""

from __future__ import annotations

LABEL = "sign"
TOOLTIP = "A written message read aloud when someone uses the sign."
EDITABLE_PROPERTIES: tuple[str, ...] = ("title", "description", "text")
CAPABILITIES: tuple[str, ...] = ("editable", "carryable", "deletable", "usable")
USE_SOUND: str | None = None
EMIT_SOUND: str | None = None
USE_COOLDOWN_MS = 0
EMIT_RANGE = 15
DIRECTIONAL = False
DEFAULT_TITLE = "Sign"
DEFAULT_PARAMS: dict = {"text": ""}
PARAM_KEYS: tuple[str, ...] = ("text",)
MAX_TEXT_LENGTH = 1000
PROPERTY_METADATA: dict[str, dict[str, object]] = {
    "title": {
        "valueType": "text",
        "tooltip": "Display name spoken and shown for this sign.",
        "maxLength": 80,
    },
    "text": {
        "valueType": "text",
        "label": "Text",
        "tooltip": "The message read when someone uses the sign.",
        "maxLength": MAX_TEXT_LENGTH,
    },
}
