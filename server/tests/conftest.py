from __future__ import annotations

import os
import re
from dataclasses import dataclass
from typing import cast
from uuid import uuid4

import pytest
from websockets.asyncio.server import ServerConnection

from app.client import ClientConnection
from app.delivery import RecordingTransport
from app.server import SignalingServer


os.environ.setdefault("CHGRID_AUTH_SECRET", "test-secret")


def assert_pin_is_private(payload: str, pin: str) -> None:
    """Check public JSON for secrets independently of random IDs and revisions."""
    assert "argon2" not in payload
    without_opaque_values = re.sub(
        r'"(?:[0-9a-f]{32}|[0-9a-f]{64}|[0-9a-f]{8}(?:-[0-9a-f]{4}){3}-[0-9a-f]{12})"',
        '"<opaque>"',
        payload,
    )
    assert pin not in without_opaque_values


@dataclass
class World:
    server: SignalingServer
    transport: RecordingTransport

    def connect(
        self, nickname: str, *, client_id: str | None = None, **fields
    ) -> ClientConnection:
        """Create an unauthenticated client outside the roster."""
        client = ClientConnection(
            websocket=cast(ServerConnection, object()),
            id=client_id if client_id is not None else uuid4().hex,
            nickname=nickname,
        )
        for name, value in fields.items():
            setattr(client, name, value)
        return client

    def join(
        self,
        nickname: str,
        *,
        x: int = 20,
        y: int = 20,
        z: int = 0,
        client_id: str | None = None,
        user_id: str | None = None,
        username: str | None = None,
        role: str = "admin",
        permissions: set[str] | None = None,
        **fields,
    ) -> ClientConnection:
        """Create an authenticated, world-ready client in the roster."""
        client = self.connect(nickname, client_id=client_id, x=x, y=y, z=z)
        client.authenticated = True
        client.user_id = client.id if user_id is None else user_id
        client.username = nickname if username is None else username
        client.role = role
        client.permissions = set(
            self.server.auth_service.list_all_permissions()
            if permissions is None
            else permissions
        )
        client.world_ready = True
        for name, value in fields.items():
            setattr(client, name, value)
        self.server.authenticated_clients[client.websocket] = client
        self.server.clients[client.websocket] = client
        if self.server.world_acoustics._loaded:
            self.server.world_acoustics.register_listener(client)
        return client


@pytest.fixture
def make_world(tmp_path):
    servers: list[SignalingServer] = []

    def make_world(**server_kwargs) -> World:
        server_kwargs.setdefault("auth_db_path", tmp_path / f"world-{len(servers)}.db")
        transport = RecordingTransport()
        server = SignalingServer(
            "127.0.0.1", 8765, None, None, transport=transport, **server_kwargs
        )
        servers.append(server)
        return World(server, transport)

    yield make_world
    for server in servers:
        server.auth_service.close()


@pytest.fixture
def world(make_world) -> World:
    return make_world()


def make_teleporter(
    server: SignalingServer, owner, destination: str = "0, 0, 0", style: str = "fade"
):
    """A Teleporter preset widget sending its user to `destination`, not yet placed.

    It fades by default so runtime tests can rely on the fixed two-second transition.
    """
    from app.item_presets import apply_preset
    from app.item_rules.model import set_shown_variable

    item = server.item_service.default_item(owner, "widget")
    apply_preset(item, "teleporter")
    item.params["rules"][0]["actions"][0]["args"]["style"] = style
    set_shown_variable(item, "destination", destination)
    return item


async def use_item(server: SignalingServer, client, item) -> None:
    """Use an item and let the rules it fires finish, as a teleport now runs from one."""
    import json

    await server._handle_message(
        client, json.dumps({"type": "item_use", "itemId": item.id})
    )
    await server.item_runtime.rules.settle()


def make_elevator(
    server: SignalingServer,
    *,
    x: int = 10,
    y: int = 10,
    heights: tuple[int, ...] = (0, 40),
    landing: int = 0,
    **settings,
):
    """Add a World Builder elevator with stops at `heights`, parked at `landing`."""
    from app.elevator_service import vertical_stops

    stops = vertical_stops(x, y, heights)
    return server.elevator_service.add(
        {
            "stops": [stop.model_dump() for stop in stops],
            "landingStopId": next(stop.id for stop in stops if stop.z == landing),
            **settings,
        }
    )


def stop_at(elevator, z: int) -> str:
    """The id of an elevator's stop at height `z`."""
    return next(stop.id for stop in elevator.stops if stop.z == z)
