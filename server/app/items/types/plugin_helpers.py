"""Helpers for composing item plugin module surfaces."""

from __future__ import annotations

from types import SimpleNamespace
from typing import Any

from ..capabilities import ItemCapability, compose_capabilities

from ..emit_validation import (
    validate_emit_direction,
    validate_emit_properties,
)


SHARED_EMIT_EDITABLE_PROPERTIES: tuple[str, ...] = (
    "emitSound",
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


def _compose_shared_emit_metadata(
    authored_metadata: dict[str, dict[str, object]],
    *,
    always_visible_keys: tuple[str, ...] = (),
) -> dict[str, dict[str, object]]:
    """Merge shared metadata while preserving authored labels, ranges, and copy."""

    metadata = {key: dict(value) for key, value in _shared_emit_metadata().items()}
    metadata.update({key: dict(value) for key, value in authored_metadata.items()})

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


def build_item_module(
    definition: Any,
    *,
    validate_update: Any,
    use_item: Any = None,
    secondary_use_item: Any = None,
    interact: Any = None,
    include_emit_controls: bool = True,
    validate_shared_emit: bool = True,
    always_visible_emit_keys: tuple[str, ...] = (),
    capabilities: tuple[ItemCapability, ...] = (),
) -> Any:
    """Compose a plugin module-like object from split definition/validator/actions files."""

    exports: dict[str, Any] = {
        name: getattr(definition, name) for name in dir(definition) if name.isupper()
    }
    exports["validate_update"] = validate_update
    exports["use_item"] = use_item
    if interact is not None:
        exports["interact"] = interact
    if secondary_use_item is not None:
        exports["secondary_use_item"] = secondary_use_item

    if include_emit_controls:

        def validate_emitter(item: Any, next_params: dict) -> dict:
            """Normalize the fields owned by the emitter capability."""
            return {
                **validate_emit_direction(item.params, next_params),
                **validate_emit_properties(item.params, next_params),
            }

        emitter = ItemCapability(
            name="audio_emission",
            defaults={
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
            },
            metadata=_compose_shared_emit_metadata(
                {},
                always_visible_keys=always_visible_emit_keys,
            ),
            editable=SHARED_EMIT_EDITABLE_PROPERTIES,
            validate=validate_emitter if validate_shared_emit else None,
        )
        exports["PROPERTY_METADATA"] = _compose_shared_emit_metadata(
            exports.get("PROPERTY_METADATA", {}),
            always_visible_keys=always_visible_emit_keys,
        )
        # Shared emitter controls follow the item's unique controls.
        exports["EDITABLE_PROPERTIES"] = tuple(
            key
            for key in exports.get("EDITABLE_PROPERTIES", ())
            if key not in SHARED_EMIT_EDITABLE_PROPERTIES
        )
        capabilities = (emitter, *capabilities)
    if capabilities:
        compose_capabilities(exports, capabilities)
    if not callable(exports.get("use_item")):
        raise ValueError(
            "item module requires a use action or a capability providing one"
        )
    return SimpleNamespace(**exports)
