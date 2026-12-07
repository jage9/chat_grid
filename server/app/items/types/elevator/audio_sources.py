"""Elevator-owned cabin source and acoustic-zone capability."""

from ....protocol_models.items import WorldItem
from ....spatial_volumes import Bounds
from ....world_audio_sources import WorldAudioSource, item_source_id


def audio_sources(item: WorldItem, radius: float) -> tuple[WorldAudioSource, ...]:
    """Follow transient cabin height while leaving the persisted landing untouched."""
    z = (
        item.elevatorTravelZ
        if item.elevatorTravelZ is not None
        else float(item.params.get("currentZ", item.z))
    )
    return (
        WorldAudioSource(
            item_source_id(item.id, "cabin"),
            item.id,
            Bounds(item.x, item.y, z, item.x, item.y, z),
            radius,
            zone_id=f"elevator:{item.id}",
            provides_acoustic_zone=True,
        ),
    )
