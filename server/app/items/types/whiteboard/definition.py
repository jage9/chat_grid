"""Whiteboard metadata and limits shared by its authoritative actions."""

LABEL = "whiteboard"
TOOLTIP = "A shared list of messages that people can read, add, replace or erase."
EDITABLE_PROPERTIES: tuple[str, ...] = (
    "title",
    "description",
)
CAPABILITIES: tuple[str, ...] = ("editable", "carryable", "deletable", "usable")
USE_SOUND = "sounds/whiteboard.ogg"
EMIT_SOUND: str | None = None
USE_COOLDOWN_MS = 0
EMIT_RANGE = 15
DIRECTIONAL = False
DEFAULT_TITLE = "whiteboard"
DEFAULT_PARAMS: dict = {"entries": []}
PARAM_KEYS: tuple[str, ...] = ("entries",)
MAX_ENTRIES = 20
MAX_MESSAGE_LENGTH = 255
INTERACTION_METADATA = {
    "maxEntries": MAX_ENTRIES,
    "maxMessageLength": MAX_MESSAGE_LENGTH,
}
PROPERTY_METADATA: dict[str, dict[str, object]] = {
    "title": {
        "valueType": "text",
        "tooltip": "Display name for this whiteboard.",
        "maxLength": 80,
    },
    "entries": {
        "valueType": "text",
        "tooltip": "Messages shared by everyone using this board.",
    },
}
INSTANCE_PARAMS = ("entries",)
