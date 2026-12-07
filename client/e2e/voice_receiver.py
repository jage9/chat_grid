"""A grid player that listens through LiveKit for the voice browser test.

It logs in through the grid like any client, joins LiveKit with the token the
grid issues, and keeps asking LiveKit for every published track, the way a
modified client would. Audible frames therefore show what LiveKit forwards,
not what a well-behaved browser chooses to play.

The test drives it with one JSON command per stdin line and reads one JSON
reply per stdout line:

- ``{"cmd": "frames"}`` returns, by publisher identity, every frame received
  (``total``) and the frames carrying sound (``audible``).
- ``{"cmd": "participants"}`` lists the identities LiveKit shows in the room.
- ``{"cmd": "walk", "x": 30}`` walks east or west until the grid confirms
  that column, and returns the confirmed position.
- ``{"cmd": "send", "packet": {...}, "await": "type"}`` sends a grid packet
  and returns the next packet of that type.
"""

import asyncio
from collections import Counter
from contextlib import suppress
import json
import os
import sys

from livekit import rtc
from websockets.asyncio.client import connect


WEB = os.environ["CHGRID_E2E_ORIGIN"]


def reply(value: object) -> None:
    """Write one reply line for the test."""
    print(json.dumps(value), flush=True)


async def main() -> None:
    """Log in, join voice, then serve commands until stdin closes."""
    total: Counter[str] = Counter()
    audible: Counter[str] = Counter()
    waiters: dict[str, asyncio.Future[dict]] = {}
    room = rtc.Room()
    readers: list[asyncio.Task[None]] = []
    position: dict = {}
    moved = asyncio.Event()

    async with connect(WEB.replace("http", "ws") + "/ws", origin=WEB) as grid:

        async def receive(packet_type: str) -> dict:
            while True:
                packet = json.loads(await grid.recv())
                if packet["type"] == packet_type:
                    return packet

        await receive("auth_required")
        await grid.send(
            json.dumps(
                {
                    "type": "auth_login",
                    "username": sys.argv[1],
                    "password": os.environ["CHGRID_E2E_PASSWORD"],
                }
            )
        )
        assert (await receive("auth_result"))["ok"]
        await receive("welcome")
        await grid.send(json.dumps({"type": "welcome_ready"}))
        welcome = await receive("welcome")
        me = welcome["id"]
        position.update(welcome["player"])
        voice = await receive("livekit_token")

        async def listen() -> None:
            async for raw in grid:
                packet = json.loads(raw)
                kind = packet["type"]
                if kind == "update_position":
                    if packet["id"] != me:
                        continue
                    position.update(packet)
                    moved.set()
                waiter = waiters.pop(kind, None)
                if waiter and not waiter.done():
                    waiter.set_result(packet)

        async def monitor(track: rtc.Track, identity: str) -> None:
            stream = rtc.AudioStream(track)
            try:
                async for event in stream:
                    total[identity] += 1
                    if max(event.frame.data, default=0) > 500:
                        audible[identity] += 1
            finally:
                await stream.aclose()

        def subscribed(track, _publication, participant) -> None:
            if track.kind == rtc.TrackKind.KIND_AUDIO:
                readers.append(
                    asyncio.create_task(monitor(track, participant.identity))
                )

        async def insist() -> None:
            # Request every track, allowed or not, as a modified client could.
            while True:
                for participant in room.remote_participants.values():
                    for publication in participant.track_publications.values():
                        publication.set_subscribed(True)
                await asyncio.sleep(0.2)

        room.on("track_subscribed", subscribed)
        await room.connect(voice["url"], voice["token"])
        tasks = [asyncio.create_task(listen()), asyncio.create_task(insist())]
        reply(
            {"id": me, "identity": room.local_participant.identity, "x": position["x"]}
        )

        async def expect(kind: str) -> dict:
            waiters[kind] = asyncio.get_running_loop().create_future()
            return waiters[kind]

        try:
            while line := await asyncio.to_thread(sys.stdin.readline):
                command = json.loads(line)
                if command["cmd"] == "frames":
                    reply(
                        {
                            identity: {
                                "total": total[identity],
                                "audible": audible[identity],
                            }
                            for identity in total
                        }
                    )
                    continue
                if command["cmd"] == "participants":
                    reply(list(room.remote_participants))
                    continue
                if command["cmd"] == "walk":
                    async with asyncio.timeout(30):
                        while position["x"] != command["x"]:
                            step = 1 if command["x"] > position["x"] else -1
                            moved.clear()
                            await grid.send(
                                json.dumps({"type": "move", "dx": step, "dy": 0})
                            )
                            # The grid paces walking; a refused step leaves x unchanged.
                            with suppress(TimeoutError):
                                async with asyncio.timeout(1):
                                    await moved.wait()
                    reply(position)
                    continue
                waiter = await expect(command["await"])
                await grid.send(json.dumps(command["packet"]))
                async with asyncio.timeout(5):
                    reply(await waiter)
        finally:
            for task in tasks + readers:
                task.cancel()
            for task in tasks + readers:
                with suppress(asyncio.CancelledError, Exception):
                    await task
            await room.disconnect()


if __name__ == "__main__":
    asyncio.run(main())
