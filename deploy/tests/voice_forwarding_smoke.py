# /// script
# requires-python = ">=3.11"
# dependencies = ["livekit==1.1.20", "livekit-api==1.2.0"]
# ///
"""Exercise publisher allowlists against a loopback LiveKit development server."""

import asyncio
from array import array
from contextlib import suppress
from math import pi, sin
from uuid import uuid4

from livekit import api, rtc


async def main() -> None:
    """Verify deny, allow and revoke with an independently subscribing listener."""
    room_name = f"chatgrid-acoustics-{uuid4().hex}"
    publisher, listener = rtc.Room(), rtc.Room()
    audible_frames = 0
    readers = []

    async def monitor(track):
        nonlocal audible_frames
        stream = rtc.AudioStream(track)
        try:
            async for event in stream:
                if max(event.frame.data, default=0) > 500:
                    audible_frames += 1
        finally:
            await stream.aclose()

    listener.on(
        "track_subscribed",
        lambda track, *_: readers.append(asyncio.create_task(monitor(track))),
    )

    async def wait_for_audio():
        previous = audible_frames
        async with asyncio.timeout(12):
            while audible_frames - previous < 10:
                await asyncio.sleep(0.05)

    async def join(room: rtc.Room, identity: str) -> None:
        token = (
            api.AccessToken("devkey", "secret")
            .with_identity(identity)
            .with_grants(api.VideoGrants(room_join=True, room=room_name))
            .to_jwt()
        )
        await room.connect(
            "ws://127.0.0.1:7880", token, rtc.RoomOptions(auto_subscribe=True)
        )

    source = rtc.AudioSource(48000, 1)

    async def tone() -> None:
        samples = array("h", (int(8000 * sin(2 * pi * i / 48)) for i in range(480)))
        frame = rtc.AudioFrame(samples.tobytes(), 48000, 1, 480)
        while True:
            await source.capture_frame(frame)

    feed = None
    try:
        await join(publisher, "speaker")
        permissions = publisher.local_participant.set_track_subscription_permissions
        permissions(allow_all_participants=False)
        track = rtc.LocalAudioTrack.create_audio_track("synthetic tone", source)
        await publisher.local_participant.publish_track(track)
        feed = asyncio.create_task(tone())

        # The receiver deliberately leaves automatic subscription enabled. A
        # catalog-only or browser-only mute would still deliver this track.
        await join(listener, "listener")
        async with asyncio.timeout(8):
            while not any(
                p.track_publications for p in listener.remote_participants.values()
            ):
                await asyncio.sleep(0.05)
        publication = next(
            iter(listener.remote_participants["speaker"].track_publications.values())
        )
        publication.set_subscribed(True)
        await asyncio.sleep(1)
        assert not readers, "SFU delivered a denied track"

        grants = [
            rtc.ParticipantTrackPermission(
                participant_identity="listener", allow_all=True
            )
        ]
        permissions(allow_all_participants=False, participant_permissions=grants)
        await wait_for_audio()
        permissions(allow_all_participants=False)
        await asyncio.sleep(2)
        previous = audible_frames
        publication.set_subscribed(True)
        await asyncio.sleep(2)
        assert audible_frames == previous, "SFU continued forwarding after revocation"
        permissions(allow_all_participants=False, participant_permissions=grants)
        await wait_for_audio()

        # A brief loss of range leaves the receiver subscribed through its fade.
        permissions(allow_all_participants=False)
        await asyncio.sleep(0.1)
        permissions(allow_all_participants=False, participant_permissions=grants)
        await asyncio.sleep(1)
        await wait_for_audio()
        print("Verified denial, grant, revocation, regrant and return during a fade.")
    finally:
        if feed is not None:
            feed.cancel()
            with suppress(asyncio.CancelledError):
                await feed
        for reader in readers:
            reader.cancel()
        await asyncio.gather(*readers, return_exceptions=True)
        await listener.disconnect()
        await publisher.disconnect()
        await source.aclose()


if __name__ == "__main__":
    asyncio.run(main())
