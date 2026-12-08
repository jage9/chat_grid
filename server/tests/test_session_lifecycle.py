"""A departed session leaves no server-side work, lease or subscription behind."""

import asyncio
import json
from typing import cast

import pytest

from websockets.asyncio.server import ServerConnection

from app.item_presets import apply_preset
from app.models import (
    BroadcastChatMessagePacket,
    BroadcastPositionPacket,
    ItemPianoNoteBroadcastPacket,
    ItemPianoStatusPacket,
    WorldSoundInterestResultPacket,
    WorldSoundPacket,
)
from .test_single_session_connections import Socket


def references(obj, client_id, path="server", seen=None):
    """List live server structures that still name a session's connection id."""
    seen = set() if seen is None else seen
    if id(obj) in seen or path.startswith("server.delivery.transport"):
        return []
    seen.add(id(obj))
    found = []

    def names(value):
        if isinstance(value, str):
            return client_id in value  # owners such as "session:<id>"
        if getattr(value, "id", None) == client_id:
            return True
        return isinstance(value, tuple) and any(names(part) for part in value)

    if isinstance(obj, dict):
        for key, value in list(obj.items()):
            if names(key):
                found.append(f"{path}[{key!r}]")
            found += references(value, client_id, f"{path}[]", seen)
    elif isinstance(obj, (set, frozenset, list, tuple)):
        for value in list(obj):
            if names(value):
                found.append(f"{path} holds it")
            found += references(value, client_id, f"{path}[]", seen)
    elif isinstance(obj, asyncio.Task):
        if not obj.done():
            found += references(obj.get_coro(), client_id, f"{path}.coro", seen)
    elif hasattr(obj, "cr_frame") and obj.cr_frame is not None:
        for name, value in obj.cr_frame.f_locals.items():
            if names(value):
                found.append(f"{path}:{name}")
    elif type(obj).__module__.startswith("app") and hasattr(obj, "__dict__"):
        if type(obj).__name__ == "ClientConnection" and obj.id == client_id:
            return [f"{path} is the departed connection"]
        for name, value in vars(obj).items():
            found += references(value, client_id, f"{path}.{name}", seen)
    return found


async def send(world, client, **body):
    await world.server._handle_message(client, json.dumps(body))


async def login(world, username):
    client = world.connect("visitor", websocket=cast(ServerConnection, Socket()))
    await send(
        world, client, type="auth_login", username=username, password="password99"
    )
    await send(world, client, type="welcome_ready")
    return client


async def no_wait(_seconds: float) -> None:
    return None


async def busy_session(world, username, observer):
    """Log in, then confirm each piece of held or scheduled work was accepted."""
    server, transport = world.server, world.transport
    actor = await login(world, username)

    start = actor.x, actor.y
    await send(world, actor, type="move", dx=1, dy=0)
    assert (actor.x, actor.y) == (start[0] + 1, start[1]), "the step was refused"
    seen = transport.last_packet_of_type(observer, BroadcastPositionPacket)
    assert (seen.id, seen.x) == (actor.id, actor.x)

    wheel = server.item_service.default_item(actor, "widget")
    apply_preset(wheel, "wheel")
    server.item_service.add_item(wheel)
    await send(world, actor, type="item_use", itemId=wheel.id)
    assert server.item_runtime.rules._running, "no wheel result was scheduled"

    piano = server.item_service.default_item(actor, "piano")
    server.item_service.add_item(piano)
    await send(world, actor, type="item_use", itemId=piano.id)
    session = transport.last_packet_of_type(actor, ItemPianoStatusPacket).sessionId
    await send(
        world,
        actor,
        type="item_piano_note",
        itemId=piano.id,
        sessionId=session,
        keyId="KeyA",
        midi=60,
        on=True,
    )
    note = transport.last_packet_of_type(observer, ItemPianoNoteBroadcastPacket)
    assert (note.senderId, note.on) == (actor.id, True), "the note was not held"

    await server.delivery.send(
        actor,
        WorldSoundPacket(
            type="world_sound",
            sound="/sounds/test.ogg",
            x=actor.x,
            y=actor.y,
            z=0,
            acousticZoneId="floor:0",
        ),
    )
    playback = transport.last_packet_of_type(actor, WorldSoundPacket).playbackId
    before = len(transport.packets_of_type(actor, WorldSoundInterestResultPacket))
    await send(
        world, actor, type="world_sound_interest", playbackId=playback, action="begin"
    )
    assert (
        len(transport.packets_of_type(actor, WorldSoundInterestResultPacket)) == before
    ), "the playback lease was refused"
    assert playback in server.transient_acoustics.sessions[actor.id].active
    return actor


async def test_repeated_sessions_leave_no_server_state_behind(world):
    server = world.server
    server.auth_service.register("stay", "password99")
    server.auth_service.register("leave", "password99")
    observer = await login(world, "stay")
    server.item_runtime.rules.sleep = no_wait

    for cycle in range(3):
        actor = await busy_session(world, "leave", observer)
        # A rule firing outlives its actor by design; let the spin finish.
        await server.item_runtime.rules.settle()
        actor.revoked = True
        async with server._world_gate.operation():
            await server._disconnect_client(actor)
        await asyncio.sleep(0)

        assert references(server, actor.id) == [], f"cycle {cycle}"
        assert (
            world.transport.last_packet_of_type(
                observer, BroadcastChatMessagePacket
            ).message
            == "leave has logged out."
        )
        released = world.transport.last_packet_of_type(
            observer, ItemPianoNoteBroadcastPacket
        )
        assert (released.senderId, released.on) == (actor.id, False)


async def test_shutdown_with_a_busy_session_leaves_no_task_running(world, monkeypatch):
    from app import server as server_module

    server = world.server
    before = set(asyncio.all_tasks())
    entered = asyncio.Event()

    class Serving:
        async def __aenter__(self):
            entered.set()

        async def __aexit__(self, *args):
            pass

    monkeypatch.setattr(server_module, "serve", lambda *args, **kwargs: Serving())
    serving = asyncio.create_task(server.start())
    await entered.wait()
    server.auth_service.register("busy", "password99")
    server.auth_service.register("watch", "password99")
    await busy_session(world, "busy", await login(world, "watch"))
    assert set(asyncio.all_tasks()) - before - {serving}, (
        "scheduled work should be running"
    )

    serving.cancel()
    with pytest.raises(asyncio.CancelledError):
        await serving
    assert set(asyncio.all_tasks()) == before


async def test_shutdown_cancels_a_pending_reboot(world, monkeypatch):
    from app import server as server_module
    from app.domains import chat

    server = world.server
    before = set(asyncio.all_tasks())
    entered = asyncio.Event()
    killed = []

    class Serving:
        async def __aenter__(self):
            entered.set()

        async def __aexit__(self, *args):
            pass

    monkeypatch.setattr(server_module, "serve", lambda *args, **kwargs: Serving())
    monkeypatch.setattr(chat.os, "kill", lambda *args: killed.append(args))
    serving = asyncio.create_task(server.start())
    await entered.wait()
    server.auth_service.register("admin", "password99", role="admin")
    admin = await login(world, "admin")
    await send(
        world, admin, type="chat_submit", requestId="reboot", message="/reboot soon"
    )
    assert (
        world.transport.last_packet_of_type(admin, BroadcastChatMessagePacket).message
        == "Server rebooting in 5 seconds. soon"
    )

    serving.cancel()
    with pytest.raises(asyncio.CancelledError):
        await serving
    assert set(asyncio.all_tasks()) == before
    assert killed == []
