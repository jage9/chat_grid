"""All transient producers share identities; connection checks own authorization."""

from app.models import ItemClockAnnouncePacket, ItemUseSoundPacket, WorldSoundPacket


def test_transient_producers_share_unique_compact_playback_identities():
    fields = dict(x=2, y=0, z=0, acousticZoneId="floor:0")
    sounds = [
        WorldSoundPacket(type="world_sound", sound="/sounds/test.ogg", **fields),
        ItemUseSoundPacket(
            type="item_use_sound", itemId="item", sound="/sounds/test.ogg", **fields
        ),
        ItemClockAnnouncePacket(
            type="item_clock_announce",
            itemId="clock",
            sounds=["/sounds/test.ogg"],
            **fields,
        ),
    ]
    assert len({sound.playbackId for sound in sounds}) == len(sounds)
    assert all(0 < len(sound.playbackId) < 32 for sound in sounds)
