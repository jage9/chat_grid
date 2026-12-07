"""Elevator-owned cabin source and acoustic-zone capability."""

from ....acoustics import AcousticEnclosure
from ....protocol_models.items import WorldItem
from ....spatial_volumes import Bounds
from ....world_audio_sources import WorldAudioSource, item_source_id


def elevator_acoustic_zone_id(item_id: str) -> str:
    """Return the stable zone ID shared by the car and its occupants."""
    return f"elevator:{item_id}"


def audio_sources(item: WorldItem, radius: float) -> tuple[WorldAudioSource, ...]:
    """Follow transient cabin height while leaving the persisted landing untouched."""
    z = (
        item.elevatorTravelZ
        if item.elevatorTravelZ is not None
        else float(item.params.get("currentZ", item.z))
    )
    state = item.params.get("state", "idle")
    enclosure = AcousticEnclosure(
        sound_transmission=0.25,
        occlusion_lowpass_hz=800.0,
        is_open=state == "door_open",
        phase_state=state if state in ("opening", "arriving", "closing") else None,
    )
    return (
        WorldAudioSource(
            item_source_id(item.id, "cabin"),
            item.id,
            Bounds(item.x, item.y, z, item.x, item.y, z),
            radius,
            zone_id=elevator_acoustic_zone_id(item.id),
            enclosure=enclosure,
        ),
    )
