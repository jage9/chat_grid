"""Deterministic ownership, notification ordering and membership regressions."""

import asyncio

import pytest

from app.runtime_tasks import RuntimeTasks
from app.world_events import Membership, WorldEvent, WorldEvents


@pytest.mark.asyncio
async def test_owner_cancellation_preserves_other_owner_and_can_restart():
    tasks = RuntimeTasks()
    started = asyncio.Event()
    cleaned = asyncio.Event()

    async def work():
        try:
            started.set()
            await asyncio.Future()
        finally:
            cleaned.set()

    first = tasks.spawn("item", work())
    other = tasks.spawn("session", asyncio.sleep(100))
    await started.wait()
    stopped = tasks.cancel("item")
    assert first.cancelling()
    assert not other.cancelling()
    await stopped
    assert cleaned.is_set()
    await tasks.close()
    restarted = tasks.spawn("item", asyncio.sleep(0))
    await restarted
    await tasks.close()


@pytest.mark.asyncio
async def test_periodic_serial_delay_failure_recovery_and_cleanup():
    permits = asyncio.Queue()
    delays = []
    calls = []
    errors = []

    async def sleep(delay):
        delays.append(delay)
        await permits.get()

    async def tick():
        calls.append(len(calls))
        if len(calls) == 1:
            raise ValueError("retry")

    tasks = RuntimeTasks(sleep=sleep)
    tasks.periodic("clock", 0.25, tick, on_error=errors.append)
    await asyncio.sleep(0)
    assert not calls
    await permits.put(None)
    await asyncio.sleep(0)
    await permits.put(None)
    await asyncio.sleep(0)
    assert calls == [0, 1]
    assert len(errors) == 1
    assert delays == [0.25, 0.25, 0.25]
    await tasks.close()


@pytest.mark.asyncio
async def test_events_order_and_owner_release_during_delivery():
    events = WorldEvents()
    seen = []

    async def first(event):
        seen.append(("first", event))
        events.release("second")

    async def second(event):
        seen.append(("second", event))

    events.subscribe("first", ["movement"], first)
    events.subscribe("second", ["movement"], second)
    remove = events.subscribe("other", ["item_used"], second)
    move = WorldEvent("movement", "player")
    await events.publish(move)
    assert seen == [("first", move)]
    remove()
    remove()
    events.clear()
    await events.publish(move)
    assert len(seen) == 1


def test_membership_stable_overlap_exit_entry_and_restore():
    membership = Membership()
    assert membership.update("player", ["b", "a", "a"]) == (
        WorldEvent("enter", "player", "a"),
        WorldEvent("enter", "player", "b"),
    )
    assert membership.update("player", ["b", "a"]) == ()
    assert membership.update("player", ["c", "b"]) == (
        WorldEvent("exit", "player", "a"),
        WorldEvent("enter", "player", "c"),
    )
    assert len(membership.remove("player")) == 2
    assert membership.remove("player") == ()
    membership.update("player", ["a"])
    membership.clear()
    assert membership.remove("player") == ()


@pytest.mark.asyncio
async def test_server_disconnect_and_restore_emit_after_commit(world):
    from app.world_restore import reconcile_world_restore

    server = world.server
    client = world.join("departing")
    seen = []

    async def observe(event):
        seen.append(event)
        if event.kind == "disconnected":
            assert client.websocket not in server.clients

    server.world_events.subscribe(
        "world-service", ["disconnected", "world_restored"], observe
    )
    session_calls = []

    async def stale(event):
        session_calls.append(event)

    server.world_events.subscribe("session:" + client.id, ["disconnected"], stale)
    server.world_events.subscribe("item:old-world", ["world_restored"], stale)
    await server._disconnect_client(client)
    await server._disconnect_client(client)
    await reconcile_world_restore(server, {})
    assert seen == [
        WorldEvent("disconnected", client.id),
        WorldEvent("world_restored", "world"),
    ]
    assert session_calls == []


@pytest.mark.asyncio
async def test_committed_position_broadcasts_update_region_membership_once(world):
    from app.acoustic_zones import client_position_packet
    from app.models import NamedRegion

    server = world.server
    client = world.join("mover", x=1, y=1, z=0)
    server.region_service.regions["room"] = NamedRegion(
        id="room",
        name="Room",
        floorZ=0,
        startX=2,
        endX=3,
        startY=1,
        endY=1,
    )
    seen = []

    async def observe(event):
        seen.append(event)

    server.world_events.subscribe("test", ["movement", "enter", "exit"], observe)
    await server.delivery.broadcast(client_position_packet(client))
    client.x = 2  # The operation commits before its position is broadcast.
    packet = client_position_packet(client)
    await server.delivery.broadcast(packet)
    await server.delivery.broadcast(packet)
    client.x = 4
    await server.delivery.broadcast(client_position_packet(client))
    assert [event.kind for event in seen] == [
        "movement",
        "enter",
        "movement",
        "exit",
        "movement",
    ]
    assert sum(event == WorldEvent("enter", client.id, "room") for event in seen) == 1


@pytest.mark.asyncio
async def test_committed_item_events_emit_without_any_recipients(world):
    from app.models import ItemRemovePacket

    seen = []

    async def observe(event):
        seen.append(event)

    world.server.world_events.subscribe("test", ["item_removed"], observe)
    await world.server.delivery.broadcast(
        ItemRemovePacket(type="item_remove", itemId="gone")
    )
    assert seen == [WorldEvent("item_removed", "gone")]


@pytest.mark.asyncio
async def test_failed_subscriber_cannot_block_committed_delivery(world):
    from app.acoustic_zones import client_position_packet
    from app.models import BroadcastPositionPacket

    listener = world.join("Listener")
    seen = []

    async def broken(event):
        raise ValueError("broken plugin")

    async def healthy(event):
        seen.append(event)

    world.server.world_events.subscribe("broken", ["movement"], broken)
    world.server.world_events.subscribe("healthy", ["movement"], healthy)
    await world.server.delivery.broadcast(client_position_packet(listener))
    assert seen == [WorldEvent("movement", listener.id)]
    assert (
        world.transport.last_packet_of_type(listener, BroadcastPositionPacket).id
        == listener.id
    )
