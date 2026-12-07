"""Piano-owned instrument anchor shared by independently scheduled notes."""

from ....protocol_models.items import WorldItem
from ....spatial_volumes import Bounds
from ....world_audio_sources import WorldAudioSource, item_source_id


def audio_sources(item: WorldItem, radius: float) -> tuple[WorldAudioSource, ...]:
    """Keep note transmission anchored to the instrument or its current carrier."""
    return (
        WorldAudioSource(
            item_source_id(item.id, "instrument"),
            item.id,
            Bounds(item.x, item.y, item.z, item.x, item.y, item.z),
            radius,
            carrier_id=item.carrierId,
        ),
    )
