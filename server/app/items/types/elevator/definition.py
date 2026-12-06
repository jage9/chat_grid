"""Elevator item static metadata and defaults."""

from __future__ import annotations


LABEL = "elevator"
TOOLTIP = "An elevator with configurable stops, a shared shaft and timed doors."
EDITABLE_PROPERTIES: tuple[str, ...] = (
    "title",
    "floorZs",
    "doorOpenSeconds",
    "speed",
    "directional",
    "facing",
    "emitRange",
    "emitVolume",
    "emitSoundSpeed",
    "emitSoundTempo",
    "emitInitialDelay",
    "emitLoopDelay",
    "emitEffects",
    "emitSound",
)
CAPABILITIES: tuple[str, ...] = ("editable", "deletable", "usable")
USE_SOUND: str | None = None
EMIT_SOUND: str | None = None
USE_COOLDOWN_MS = 500
EMIT_RANGE = 15
DIRECTIONAL = False
OCCUPIED_OFFSETS: tuple[tuple[int, int], ...] = ((0, 0),)
DEFAULT_TITLE = "Elevator"
DEFAULT_PARAMS: dict = {
    "floorZs": [0, 40],
    "currentZ": 0,
    "targetZ": None,
    "requestedZs": [],
    "state": "idle",
    "doorOpen": False,
    "doorOpenSeconds": 5,
    "speed": 10,
    "directional": False,
    "facing": 0,
    "emitRange": 15,
    "emitVolume": 100,
    "emitSoundSpeed": 50,
    "emitSoundTempo": 50,
    "emitInitialDelay": 0,
    "emitLoopDelay": 0,
    "emitEffects": [],
    "emitSound": "",
}
PARAM_KEYS: tuple[str, ...] = (
    "floorZs",
    "currentZ",
    "targetZ",
    "requestedZs",
    "state",
    "doorOpen",
    "doorOpenSeconds",
    "speed",
    "directional",
    "facing",
    "emitRange",
    "emitVolume",
    "emitSoundSpeed",
    "emitSoundTempo",
    "emitInitialDelay",
    "emitLoopDelay",
    "emitEffects",
    "emitSound",
)

PROPERTY_METADATA: dict[str, dict[str, object]] = {
    "title": {
        "valueType": "text",
        "tooltip": "Display name spoken and shown for this elevator.",
        "maxLength": 80,
    },
    "currentZ": {
        "valueType": "number",
        "label": "Current Z",
        "tooltip": "Current elevator car elevation.",
    },
    "floorZs": {
        "valueType": "text",
        "label": "Stops",
        "tooltip": "Comma-delimited stop elevations, for example 0,40. Use at least two distinct signed integers.",
        "maxLength": 1000,
    },
    "targetZ": {
        "valueType": "text",
        "label": "Target Z",
        "tooltip": "Destination elevation while the elevator is moving.",
    },
    "requestedZs": {
        "valueType": "text",
        "label": "Queued stops",
        "tooltip": "Requested stops waiting for the current trip to finish.",
    },
    "state": {
        "valueType": "text",
        "label": "State",
        "tooltip": "Current elevator movement or door state.",
    },
    "doorOpen": {
        "valueType": "boolean",
        "label": "Door open",
        "tooltip": "Whether the elevator door is open.",
    },
    "doorOpenSeconds": {
        "valueType": "number",
        "label": "Door open seconds",
        "tooltip": "Seconds the door remains fully open after its opening sound finishes.",
        "range": {"min": 0, "max": 300, "step": 0.1},
    },
    "speed": {
        "valueType": "number",
        "label": "Speed",
        "tooltip": "Vertical Z units traveled per second.",
        "range": {"min": 0.1, "max": 1000, "step": 0.1},
    },
    "directional": {
        "valueType": "boolean",
        "tooltip": "Make car audio louder in front of the elevator and quieter behind it.",
    },
    "facing": {
        "valueType": "number",
        "tooltip": "Aim the car audio when directional sound is enabled.",
        "range": {"min": 0, "max": 360, "step": 1},
        "visibleWhen": {"directional": True},
    },
    "emitRange": {
        "valueType": "number",
        "tooltip": "Maximum distance in squares for the elevator's emitted sound.",
        "range": {"min": 1, "max": 20, "step": 1},
    },
    "emitVolume": {
        "valueType": "number",
        "tooltip": "Set how loud the car audio is before distance and obstruction reduce it.",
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
        "tooltip": "Delay in seconds before emitted audio starts.",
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
    "emitSound": {
        "valueType": "sound",
        "label": "Emitted sound",
        "tooltip": "Choose the audio emitted from the elevator car as it moves and stops.",
        "maxLength": 2048,
    },
}
