"""Shared cabin-to-exterior field mapping for elevator emitter controls."""

from copy import deepcopy

OUTSIDE_EMIT_FIELDS = {
    "emitSound": "outsideEmitSound",
    "emitVolume": "outsideEmitVolume",
    "emitRange": "outsideEmitRange",
    "emitSoundSpeed": "outsideEmitSoundSpeed",
    "emitSoundTempo": "outsideEmitSoundTempo",
    "emitInitialDelay": "outsideEmitInitialDelay",
    "emitLoopDelay": "outsideEmitLoopDelay",
    "emitEffects": "outsideEmitEffects",
    "directional": "outsideDirectional",
    "facing": "outsideFacing",
}


def with_outside_emitter_fields(fields: list[dict]) -> list[dict]:
    """Reuse cabin emitter types, limits, help and visibility for exterior controls."""
    outside = []
    for field in fields:
        if field["id"] not in OUTSIDE_EMIT_FIELDS:
            continue
        row = deepcopy(field)
        row["id"] = OUTSIDE_EMIT_FIELDS[field["id"]]
        row["label"] = f"Outside {field['label'].lower()}"
        if field["id"] == "emitSound":
            row["tooltip"] = (
                "Choose audio that plays continuously outside the car, such as a motor loop. It moves with the car and is separate from the cabin's emitted sound."
            )
        else:
            row["visibleWhen"] = {
                OUTSIDE_EMIT_FIELDS.get(key, key): value
                for key, value in row.get("visibleWhen", {"emitSound": "!"}).items()
            }
        if field["id"] == "emitRange":
            row["tooltip"] = (
                "Maximum distance in squares where the exterior emitted sound can be heard."
            )
        outside.append(row)
    at = next(index for index, field in enumerate(fields) if field["id"] == "create")
    return [*fields[:at], *outside, *fields[at:]]
