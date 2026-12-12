"""Composable standard emitter fields, validation and conditional controls."""

from __future__ import annotations

from typing import Any
from collections.abc import Mapping
from .capabilities import ItemCapability, Metadata
from .emit_validation import validate_emit_direction, validate_emit_properties
from .playback_capability import playback_runtime
from ..protocol_models.items import WorldItem
from ..protocol_models.audio import EffectStage

SHARED_EMIT_EDITABLE_PROPERTIES: tuple[str, ...] = (
    "emitSound",
    "paChannel",
    "emitVolume",
    "emitRange",
    "emitSoundSpeed",
    "emitSoundTempo",
    "emitInitialDelay",
    "emitLoopDelay",
    "emitEffects",
    "directional",
    "facing",
)
SHARED_EMIT_PARAM_KEYS: tuple[str, ...] = SHARED_EMIT_EDITABLE_PROPERTIES


# The emitter's "send to PA" field, shared with the radio.
PA_SEND_METADATA: dict[str, object] = {
    "label": "Send to PA channel",
    "valueType": "sound",
    "soundPurpose": "pa",
    "tooltip": (
        "Send this item's emitted sound over a PA channel instead of playing it "
        "here. Every speaker on the channel plays it while this item is on."
    ),
    "maxLength": 2048,
    "visibleWhen": {"emitSound": "!"},
}


def normalize_pa_send(
    current_params: Mapping[str, Any], next_params: Mapping[str, Any]
) -> str:
    """The PA channel reference an emitter sends to, or empty."""
    return str(
        next_params.get("paChannel", current_params.get("paChannel", "")) or ""
    ).strip()


def hydrate_effects(item: WorldItem, raw: Mapping[str, Any]) -> None:
    """Validate the saved shared effect chain."""
    stages = raw.get("emitEffects", [])
    if not isinstance(stages, list) or len(stages) > 12:
        raise ValueError("Invalid emitted effect chain.")
    item.params["emitEffects"] = [
        EffectStage.model_validate(stage).model_dump() for stage in stages
    ]


def _shared_emit_metadata() -> dict[str, dict[str, object]]:
    """Return metadata for the standard editable emitter controls."""

    sound_condition = {"emitSound": "!"}
    return {
        "emitSound": {
            "valueType": "sound",
            "label": "Emitted sound",
            "tooltip": "Choose the audio played from this item while its emitter is enabled.",
            "maxLength": 2048,
        },
        "paChannel": dict(PA_SEND_METADATA),
        "emitVolume": {
            "valueType": "number",
            "tooltip": "Set how loud the emitted audio is before distance and obstruction reduce it.",
            "range": {"min": 0, "max": 100, "step": 1},
            "visibleWhen": sound_condition,
        },
        "emitRange": {
            "valueType": "number",
            "tooltip": "Maximum distance in squares where emitted sound can be heard.",
            "range": {"min": 1, "max": 20, "step": 1},
            "visibleWhen": sound_condition,
        },
        "emitSoundSpeed": {
            "valueType": "number",
            "tooltip": "Change playback speed and pitch together. Lower values slow and lower the sound, higher values speed and raise it. 50 keeps the original speed.",
            "range": {"min": 0, "max": 100, "step": 0.1},
            "visibleWhen": sound_condition,
        },
        "emitSoundTempo": {
            "valueType": "number",
            "tooltip": "Change playback speed while preserving pitch when sound speed is unchanged. 50 keeps the original tempo.",
            "range": {"min": 0, "max": 100, "step": 0.1},
            "visibleWhen": sound_condition,
        },
        "emitInitialDelay": {
            "valueType": "number",
            "tooltip": "Delay in seconds before emitted audio starts.",
            "range": {"min": 0, "max": 300, "step": 0.1},
            "visibleWhen": sound_condition,
        },
        "emitLoopDelay": {
            "valueType": "number",
            "tooltip": "Pause after each recording finishes before it plays again.",
            "range": {"min": 0, "max": 300, "step": 0.1},
            "visibleWhen": sound_condition,
        },
        "emitEffects": {
            "valueType": "effects",
            "label": "Effects",
            "tooltip": "Open the ordered effects applied to this emitted sound.",
            "visibleWhen": {"emitSound": "!"},
        },
        "directional": {
            "valueType": "boolean",
            "tooltip": "Make emitted audio louder in front of the item and quieter behind it.",
            "visibleWhen": sound_condition,
        },
        "facing": {
            "valueType": "number",
            "tooltip": "Aim the emitted audio when directional sound is enabled.",
            "range": {"min": 0, "max": 360, "step": 1},
            "visibleWhen": {"emitSound": "!", "directional": True},
        },
    }


def _conditional_metadata(
    metadata: Metadata,
    *,
    always_visible_keys: tuple[str, ...] = (),
) -> dict[str, dict[str, object]]:
    """Merge shared metadata while preserving authored labels, ranges, and copy."""

    # Authored widget/elevator metadata predates the shared sound visibility rule.
    # Add that rule here so every eligible plugin exposes the same control behavior.
    dependent_keys = set(SHARED_EMIT_EDITABLE_PROPERTIES) - {"emitSound"}
    for key in dependent_keys:
        value = dict(metadata[key])
        raw_visible_when = value.get("visibleWhen")
        visible_when = (
            dict(raw_visible_when) if isinstance(raw_visible_when, dict) else {}
        )
        if key in always_visible_keys:
            visible_when.pop("emitSound", None)
            if visible_when:
                value["visibleWhen"] = visible_when
            else:
                value.pop("visibleWhen", None)
            metadata[key] = value
            continue
        visible_when["emitSound"] = "!"
        if key == "facing":
            visible_when["directional"] = True
        value["visibleWhen"] = visible_when
        metadata[key] = value
    return metadata


def emitter_capability(
    definition: Any, *, always_visible: tuple[str, ...] = ()
) -> ItemCapability:
    """Compose the standard emitter with the type's defaults, ranges and copy."""
    if set(always_visible) - set(SHARED_EMIT_EDITABLE_PROPERTIES):
        raise ValueError("Unknown always-visible emitter field.")
    defaults: dict[str, object] = {
        "directional": bool(getattr(definition, "DIRECTIONAL", False)),
        "facing": 0,
        "emitRange": getattr(definition, "EMIT_RANGE", 15),
        "emitVolume": 100,
        "emitSoundSpeed": 50,
        "emitSoundTempo": 50,
        "emitInitialDelay": 0,
        "emitLoopDelay": 0,
        "emitEffects": [],
        "emitSound": getattr(definition, "EMIT_SOUND", None) or "",
        "paChannel": "",
    }
    bounds = (
        getattr(definition, "PROPERTY_METADATA", {})
        .get("emitRange", {})
        .get("range", {})
    )
    minimum, maximum = bounds.get("min", 1), bounds.get("max", 20)

    def validate(item: WorldItem, next_params: dict) -> dict:
        return {
            **validate_emit_direction(item.params, next_params),
            **validate_emit_properties(
                item.params, next_params, range_minimum=minimum, range_maximum=maximum
            ),
            "paChannel": normalize_pa_send(item.params, next_params),
        }

    return ItemCapability(
        name="emitter",
        params=SHARED_EMIT_PARAM_KEYS,
        defaults=defaults,
        metadata=_shared_emit_metadata(),
        editable=SHARED_EMIT_EDITABLE_PROPERTIES,
        validate=validate,
        hydrate=lambda item, raw, geometry: hydrate_effects(item, raw),
        configure_metadata=lambda metadata: _conditional_metadata(
            metadata, always_visible_keys=always_visible
        ),
        runtime_factory=playback_runtime,
    )
