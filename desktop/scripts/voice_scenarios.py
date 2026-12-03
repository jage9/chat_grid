"""Generate native SFU test scenarios using the real grid audio projection."""

import json
from contextlib import ExitStack, closing
from pathlib import Path
import sys
import tempfile
from typing import cast

from websockets.asyncio.server import ServerConnection

from app.acoustic_zones import client_position_packet
from app.client import ClientConnection
from app.models import ElevatorAcousticPhase, ItemUpsertPacket, WorldItem
from app.server import SignalingServer


def main():
    with ExitStack() as resources:
        temporary = resources.enter_context(
            tempfile.TemporaryDirectory(prefix="chatgrid-voice-world-")
        )
        grid = SignalingServer(
            "127.0.0.1",
            0,
            None,
            None,
            auth_db_path=Path(temporary, "accounts.db"),
            auth_token_hash_secret="disposable-voice-fixture",
        )
        resources.enter_context(closing(grid.auth_service))
        listener = ClientConnection(
            websocket=cast(ServerConnection, object()),
            id="listener",
            nickname="Listener",
        )
        speaker = ClientConnection(
            websocket=cast(ServerConnection, object()), id="speaker", nickname="Speaker"
        )
        for peer in (listener, speaker):
            peer.authenticated = True
            peer.world_ready = True
            peer.y = 0
            grid.clients[peer.websocket] = peer
        cabin = WorldItem(
            id="car",
            type="elevator",
            title="Lift",
            x=0,
            y=0,
            z=0,
            createdBy="fixture",
            createdByName="Fixture",
            updatedBy="fixture",
            updatedByName="Fixture",
            createdAt=0,
            updatedAt=0,
            version=1,
            capabilities=[],
            params={"state": "idle"},
        )
        grid.items[cabin.id] = cabin
        scenarios = {}
        for name, lx, lz, lc, sx, sz, sc, status in (
            ("right", 0, 0, False, 8, 0, False, "idle"),
            ("above", 0, 0, False, 8, 50, False, "idle"),
            ("left", 0, 0, False, -8, 0, False, "idle"),
            ("closed", 0, 0, True, -8, 0, False, "moving"),
            ("cabin", 0, 0, True, 0, 0, True, "moving"),
            ("opening", 0, 40, True, -8, 40, False, "opening"),
            ("different_floor", 0, 0, False, -8, 40, False, "door_open"),
            ("landed", 0, 0, False, -8, 0, False, "idle"),
        ):
            listener.x, listener.z, listener.elevator_id = lx, lz, "car" if lc else None
            speaker.x, speaker.z, speaker.elevator_id = sx, sz, "car" if sc else None
            cabin.params["state"] = status
            cabin.params["currentZ"] = lz
            cabin.elevatorAcousticPhase = (
                ElevatorAcousticPhase(
                    id=1, state="opening", elapsedMs=0, durationMs=100
                )
                if status == "opening"
                else None
            )
            packets = [
                ItemUpsertPacket(type="item_upsert", item=cabin),
                client_position_packet(listener),
                client_position_packet(speaker),
            ]
            grid.audio_projections.forget(listener.id)
            audience = grid.audio_projections.voice(listener, packets[-1])
            assert audience is not None
            scenarios[name] = [
                packet.model_dump(exclude_none=True) for packet in [*packets, audience]
            ]
        Path(sys.argv[1]).write_text(json.dumps(scenarios), encoding="utf-8")


if __name__ == "__main__":
    main()
