"""Widget item static metadata and defaults."""

from __future__ import annotations

from ....item_geometry import ITEM_SPAN_LIMIT

LABEL = "widget"
VARIABLE_BOUNDS = True
TOOLTIP = "An object with a configurable area, emitted audio and a sound when used."
EDITABLE_PROPERTIES: tuple[str, ...] = (
    "title",
    "description",
    "width",
    "depth",
    "height",
    "enabled",
    "useSound",
    "useSoundSelection",
    "useCooldownMs",
)

CAPABILITIES: tuple[str, ...] = ("editable", "carryable", "deletable", "usable")
USE_SOUND: str | None = None
EMIT_SOUND: str | None = None
USE_COOLDOWN_MS = 1000
MAX_USE_COOLDOWN_MS = 60_000
EMIT_RANGE = 15
DIRECTIONAL = False
DEFAULT_TITLE = "widget"
DEFAULT_PARAMS: dict = {
    "enabled": True,
    "useCooldownMs": USE_COOLDOWN_MS,
    "directional": False,
    "facing": 0,
    "emitRange": 15,
    "emitVolume": 100,
    "emitSoundSpeed": 50,
    "emitSoundTempo": 50,
    "emitInitialDelay": 0,
    "emitLoopDelay": 0,
    "emitEffects": [],
    "useSound": "",
    "useSoundSelection": "random",
    "emitSound": "",
}
PARAM_KEYS: tuple[str, ...] = (
    "enabled",
    "useCooldownMs",
    "directional",
    "facing",
    "emitRange",
    "emitVolume",
    "emitSoundSpeed",
    "emitSoundTempo",
    "emitInitialDelay",
    "emitLoopDelay",
    "emitEffects",
    "useSound",
    "useSoundSelection",
    "emitSound",
)

PROPERTY_METADATA: dict[str, dict[str, object]] = {
    **{
        field: {
            "label": field.capitalize(),
            "valueType": "number",
            "tooltip": f"Number of squares extending {direction} along {axis}, including the widget's starting square.",
            "range": {"min": 1, "max": ITEM_SPAN_LIMIT, "step": 1},
        }
        for field, axis, direction in (
            ("width", "X", "east"),
            ("depth", "Y", "north"),
            ("height", "Z", "up"),
        )
    },
    "title": {
        "valueType": "text",
        "tooltip": "Display name spoken and shown for this item.",
        "maxLength": 80,
    },
    "enabled": {
        "label": "Enabled",
        "valueType": "boolean",
        "tooltip": "Whether the widget is on. Its emitted sound plays only while it is on.",
    },
    "useCooldownMs": {
        "label": "Use cooldown",
        "valueType": "number",
        "tooltip": "Milliseconds after a use before this widget can be used again.",
        "range": {"min": 0, "max": MAX_USE_COOLDOWN_MS, "step": 100},
    },
    "directional": {
        "valueType": "boolean",
        "tooltip": "Make emitted audio louder in front of the widget and quieter behind it.",
    },
    "facing": {
        "valueType": "number",
        "tooltip": "Aim the emitted audio when directional sound is enabled.",
        "range": {"min": 0, "max": 360, "step": 1},
        "visibleWhen": {"directional": True},
    },
    "emitRange": {
        "label": "Sound range",
        "valueType": "number",
        "tooltip": "Maximum distance in squares for emitted and use sounds, measured from the nearest edge of the widget. Sound stays at full volume inside its area.",
        "range": {"min": 1, "max": 20, "step": 1},
    },
    "emitVolume": {
        "valueType": "number",
        "tooltip": "Set how loud the emitted audio is before distance and obstruction reduce it.",
        "range": {"min": 0, "max": 100, "step": 1},
    },
    "emitSoundSpeed": {
        "valueType": "number",
        "tooltip": "Change playback speed and pitch together. Lower values slow and lower the sound, higher values speed and raise it. 50 keeps the original speed.",
        "range": {"min": 0, "max": 100, "step": 0.1},
    },
    "emitSoundTempo": {
        "valueType": "number",
        "tooltip": "Change playback speed while preserving pitch when sound speed is unchanged. 50 keeps the original tempo.",
        "range": {"min": 0, "max": 100, "step": 0.1},
    },
    "emitInitialDelay": {
        "valueType": "number",
        "tooltip": "Delay in seconds before emitted audio starts after this sound is enabled.",
        "range": {"min": 0, "max": 300, "step": 0.1},
    },
    "emitLoopDelay": {
        "valueType": "number",
        "tooltip": "Pause after each recording finishes before it plays again.",
        "range": {"min": 0, "max": 300, "step": 0.1},
    },
    "emitEffects": {
        "valueType": "effects",
        "label": "Effects",
        "tooltip": "Open the ordered effects applied to this emitted sound.",
        "visibleWhen": {"emitSound": "!"},
    },
    "useSound": {
        "valueType": "sound",
        "tooltip": "Choose the sound played once when someone uses the widget.",
        "maxLength": 2048,
    },
    "emitSound": {
        "valueType": "sound",
        "tooltip": "Choose the audio played from the widget while it is enabled.",
        "maxLength": 2048,
    },
}
