"""Server-authoritative item teleport transition tests."""

from __future__ import annotations

from app.item_rules.model import set_shown_variable

from .conftest import make_teleporter, use_item

import asyncio
import json

import pytest

from app.builder_authoring import revision
from app.models import (
    BroadcastPositionPacket,
    BroadcastTeleportCompletePacket,
    ItemActionResultPacket,
    ItemUpsertPacket,
    LocationArrivalPacket,
    TeleportTransitionPacket,
    BroadcastChatMessagePacket,
    WorldAcousticsPacket,
)
from app.world_audio_sources import item_source_id


class ControlledSleep:
    """Gate each injected transition half so tests advance time explicitly."""

    def __init__(self) -> None:
        self.calls: list[float] = []
        self._called = asyncio.Event()
        self._release_events: list[asyncio.Event] = []
        self._released = 0

    async def __call__(self, seconds: float) -> None:
        self.calls.append(seconds)
        release = asyncio.Event()
        self._release_events.append(release)
        self._called.set()
        await release.wait()

    async def wait_for_call(self, count: int) -> None:
        """Wait until the runtime reaches one requested half-transition."""

        while len(self.calls) < count:
            self._called.clear()
            if len(self.calls) >= count:
                return
            await self._called.wait()

    def release_next(self) -> None:
        """Release the next pending half-transition."""

        if self._released >= len(self._release_events):
            raise AssertionError("no pending transition half to release")
        self._release_events[self._released].set()
        self._released += 1


async def _drain_transition_half(sleep: ControlledSleep, count: int) -> None:
    """Release one gate after its task is known to be waiting."""

    await sleep.wait_for_call(count)
    sleep.release_next()


async def _wait_for_transition_end(server, client) -> None:
    """Wait for the owned transition task to finish its deliveries and release."""
    task = server.item_runtime.teleport._tasks.get(client.id)
    if task is not None:
        await asyncio.wait_for(task, 2)
    assert not server.item_runtime.is_teleporting(client)


@pytest.mark.asyncio
async def test_item_use_starts_authoritative_transition_and_moves_held_items(
    world,
) -> None:
    """A valid item intent starts, arrives, and completes on server timing."""

    server, transport = world.server, world.transport
    observer = world.join("observer", x=40, y=40)
    client = world.join("tester", x=5, y=6, z=0, client_id="u1", facing_deg=225)
    teleporter = make_teleporter(server, client)
    set_shown_variable(teleporter, "destination", "10, 11, 40")
    server.item_service.add_item(teleporter)
    cabinet = server.item_service.default_item(client, "widget")
    cabinet.title = "Landing cabinet"
    cabinet.x, cabinet.y, cabinet.z = 10, 11, 40
    server.item_service.add_item(cabinet)
    held = server.item_service.default_item(client, "widget")
    held.carrierId = client.id
    server.item_service.add_item(held)
    sleep = ControlledSleep()
    server.item_runtime.teleport._sleep = sleep

    await use_item(server, client, teleporter)

    action = transport.last_packet_of_type(client, ItemActionResultPacket)
    assert action.ok is True
    assert (client.x, client.y, client.z, client.facing_deg) == (5, 6, 0, 225)
    assert server.item_runtime.is_teleporting(client)
    starts = transport.packets_of_type(client, TeleportTransitionPacket)
    assert [
        (packet.phase, packet.x, packet.y, packet.z, packet.durationMs)
        for packet in starts
    ] == [("start", 10, 11, 40, 2000)]

    await _drain_transition_half(sleep, 1)
    await sleep.wait_for_call(2)
    assert sleep.calls == [1.0, 1.0]
    assert not transport.packets_of_type(client, LocationArrivalPacket)
    assert (client.x, client.y, client.z, client.facing_deg) == (10, 11, 40, 225)
    assert (
        transport.last_packet_of_type(client, TeleportTransitionPacket).phase
        == "arrive"
    )
    position = transport.last_packet_of_type(observer, BroadcastPositionPacket)
    assert (position.x, position.y, position.z, position.facingDeg) == (10, 11, 40, 225)
    # The held item lands with its carrier; web apps move it from the position.
    assert (held.x, held.y, held.z) == (10, 11, 40)
    assert not transport.packets_of_type(observer, ItemUpsertPacket)

    sleep.release_next()
    await _wait_for_transition_end(server, client)
    assert not server.item_runtime.is_teleporting(client)
    discoveries = transport.packets_of_type(client, LocationArrivalPacket)
    assert [[entry.label for entry in packet.entries] for packet in discoveries] == [
        ["Landing cabinet"]
    ]
    assert transport.packets_to(client).index(discoveries[0]) > transport.packets_to(
        client
    ).index(transport.last_packet_of_type(client, TeleportTransitionPacket))
    assert (
        transport.last_packet_of_type(client, TeleportTransitionPacket).phase
        == "complete"
    )
    arrival = transport.last_packet_of_type(observer, BroadcastTeleportCompletePacket)
    assert (arrival.x, arrival.y, arrival.z, arrival.facingDeg) == (10, 11, 40, 225)


@pytest.mark.asyncio
async def test_a_destination_that_cannot_land_is_explained_and_starts_nothing(
    world,
) -> None:
    """The user hears why; nothing moves, no transition starts, the rule stops."""

    server, transport = world.server, world.transport
    client = world.join("tester", x=5, y=6, client_id="u1")
    teleporter = make_teleporter(server, client)
    server.item_service.add_item(teleporter)

    def told() -> list[str]:
        return [
            p.message
            for p in transport.packets_of_type(client, BroadcastChatMessagePacket)
        ]

    for destination, reason in (
        ("1000001, 6, 40", "must be between"),
        ("41, 6, 40", "Teleport destination needs a platform."),
        ("7, 8, 13", "Teleport destination needs a platform."),
    ):
        set_shown_variable(teleporter, "destination", destination)
        server.item_runtime.item_last_use_ms.clear()
        transport.clear()
        await use_item(server, client, teleporter)
        assert len(told()) == 1 and reason in told()[0]
        assert not server.item_runtime.is_teleporting(client)
        assert not transport.packets_of_type(client, TeleportTransitionPacket)

    set_shown_variable(teleporter, "destination", "7, 8, 40")
    server.item_runtime.item_last_use_ms.clear()
    await use_item(server, client, teleporter)
    assert server.item_runtime.is_teleporting(client)
    await server.item_runtime.teleport.shutdown()


async def test_item_teleport_cancels_if_landing_is_removed_in_flight(world) -> None:
    """Losing a landing during travel cancels the move at arrival."""

    server, transport = world.server, world.transport
    actor = world.join("tester", x=5, y=6)
    item = make_teleporter(server, actor)
    set_shown_variable(item, "destination", "10, 11, 40")
    server.item_service.add_item(item)
    sleep = ControlledSleep()
    server.item_runtime.teleport._sleep = sleep

    await use_item(server, actor, item)
    assert transport.last_packet_of_type(actor, ItemActionResultPacket).ok
    del server.platform_service.platforms["second-floor"]
    await _drain_transition_half(sleep, 1)
    await _wait_for_transition_end(server, actor)

    phases = transport.packets_of_type(actor, TeleportTransitionPacket)
    assert [packet.phase for packet in phases] == ["start", "cancel"]
    assert phases[-1].message == "Teleport destination needs a platform."
    assert (actor.x, actor.y, actor.z) == (5, 6, 0)


@pytest.mark.asyncio
async def test_item_teleport_rejects_non_teleportable_platform(world) -> None:
    """A standing platform can explicitly reject item teleport arrivals."""

    server, transport = world.server, world.transport
    client = world.join("tester", x=5, y=6, client_id="u1")
    teleporter = make_teleporter(server, client)
    set_shown_variable(teleporter, "destination", "10, 11, 40")
    server.item_service.add_item(teleporter)

    await server._handle_message(
        client,
        json.dumps(
            dict(
                type="platform_update",
                platformId="second-floor",
                field="teleportable",
                value=False,
                expectedRevision=revision(
                    server.platform_service.platforms["second-floor"]
                ),
            )
        ),
    )

    await use_item(server, client, teleporter)

    told = transport.last_packet_of_type(client, BroadcastChatMessagePacket)
    assert told.message == "Teleporting to this platform is disabled."
    assert not server.item_runtime.is_teleporting(client)


@pytest.mark.asyncio
@pytest.mark.parametrize(("platform_id", "z"), [("ground", 0), ("second-floor", 40)])
async def test_list_teleport_rejects_non_teleportable_platform(
    world, platform_id: str, z: int
) -> None:
    """List intents cannot bypass destination platform teleportability."""

    server, transport = world.server, world.transport
    server.platform_service.platforms[platform_id].teleportable = False
    client = world.join("tester", x=5, y=6, client_id="u1")

    target = world.join("destination", x=10, y=11, z=z)
    await server._handle_message(
        client,
        json.dumps(
            {
                "type": "context_action",
                "requestId": "travel-test",
                "targetKind": "user",
                "targetId": target.id,
                "action": {"id": "teleport", "data": {}},
            }
        ),
    )

    assert (client.x, client.y, client.z) == (5, 6, 0)
    assert transport.packets_of_type(client, BroadcastTeleportCompletePacket) == []


@pytest.mark.asyncio
async def test_transition_rejects_duplicate_use_and_client_completion(world) -> None:
    """Movement, obsolete completion, and another use cannot control an active task."""

    server, transport = world.server, world.transport
    observer = world.join("observer", x=40, y=40)
    client = world.join("tester", x=5, y=6, client_id="u1")
    teleporter = make_teleporter(server, client)
    set_shown_variable(teleporter, "destination", "10, 11, 0")
    server.item_service.add_item(teleporter)
    sleep = ControlledSleep()
    server.item_runtime.teleport._sleep = sleep

    await use_item(server, client, teleporter)
    await use_item(server, client, teleporter)
    await server._handle_message(
        client,
        json.dumps({"type": "item_secondary_use", "itemId": teleporter.id}),
    )
    assert (
        transport.last_packet_of_type(client, ItemActionResultPacket).action
        == "secondary_use"
    )
    assert transport.last_packet_of_type(client, ItemActionResultPacket).ok is False
    await server._handle_message(
        client, json.dumps({"type": "turn", "direction": "right"})
    )
    assert client.facing_deg == 0
    await server._handle_message(client, json.dumps({"type": "move", "dx": 1, "dy": 1}))
    await server._handle_message(
        client,
        json.dumps({"type": "teleport_complete", "x": 30, "y": 30, "z": 0}),
    )
    assert (client.x, client.y, client.z) == (5, 6, 0)
    assert transport.packets_of_type(observer, BroadcastTeleportCompletePacket) == []
    await server.item_runtime.teleport.shutdown()


@pytest.mark.asyncio
async def test_elevator_rider_cannot_start_item_teleport(world) -> None:
    """A rider can't reach floor items, so can't start a transition from a car."""

    server, transport = world.server, world.transport
    client = world.join("tester", x=5, y=6, client_id="u1", elevator_id="car-1")
    teleporter = make_teleporter(server, client)
    set_shown_variable(teleporter, "destination", "10, 11, 40")
    server.item_service.add_item(teleporter)

    await use_item(server, client, teleporter)

    assert not transport.last_packet_of_type(client, ItemActionResultPacket).ok
    assert not server.item_runtime.is_teleporting(client)


@pytest.mark.parametrize(
    ("permissions", "offset", "expected_text"),
    [
        (set(), (0, 0), "not authorized"),
        ({"item.use"}, (1, 0), "not on your square"),
    ],
)
@pytest.mark.asyncio
async def test_teleporter_keeps_generic_permission_and_proximity_checks(
    world, permissions: set[str], offset: tuple[int, int], expected_text: str
) -> None:
    """Teleport intents still pass through shared item-use eligibility rules."""

    server, transport = world.server, world.transport
    client = world.join("tester", x=5, y=6, client_id="u1", permissions=permissions)
    teleporter = make_teleporter(server, client)
    teleporter.x += offset[0]
    teleporter.y += offset[1]
    set_shown_variable(teleporter, "destination", "10, 11, 40")
    server.item_service.add_item(teleporter)

    await use_item(server, client, teleporter)

    action = transport.last_packet_of_type(client, ItemActionResultPacket)
    assert action.ok is False
    assert expected_text in action.message.lower()
    assert not server.item_runtime.is_teleporting(client)
    assert not transport.packets_of_type(client, TeleportTransitionPacket)


@pytest.mark.asyncio
async def test_disconnect_before_midpoint_cancels_transition_task(world) -> None:
    """Disconnect cleanup cancels a pending task before it changes authority."""

    server, transport = world.server, world.transport
    client = world.join("tester", x=5, y=6, client_id="u1")
    teleporter = make_teleporter(server, client)
    set_shown_variable(teleporter, "destination", "10, 11, 40")
    server.item_service.add_item(teleporter)
    sleep = ControlledSleep()
    server.item_runtime.teleport._sleep = sleep

    await use_item(server, client, teleporter)
    await sleep.wait_for_call(1)
    server.clients.pop(client.websocket)
    await server.item_runtime.prepare_client_disconnect(client)

    assert not server.item_runtime.is_teleporting(client)
    assert (client.x, client.y, client.z) == (5, 6, 0)
    assert [
        packet.phase
        for packet in transport.packets_of_type(client, TeleportTransitionPacket)
    ] == ["start"]
    await server.item_runtime.shutdown()


@pytest.mark.asyncio
async def test_disconnect_after_midpoint_retains_authoritative_destination(
    world,
) -> None:
    """Disconnect cleanup after arrival keeps the endpoint already applied."""

    server, transport = world.server, world.transport
    client = world.join("tester", x=5, y=6, client_id="u1")
    teleporter = make_teleporter(server, client)
    set_shown_variable(teleporter, "destination", "10, 11, 40")
    server.item_service.add_item(teleporter)
    sleep = ControlledSleep()
    server.item_runtime.teleport._sleep = sleep

    await use_item(server, client, teleporter)
    await _drain_transition_half(sleep, 1)
    await sleep.wait_for_call(2)
    server.clients.pop(client.websocket)
    await server.item_runtime.prepare_client_disconnect(client)

    assert not server.item_runtime.is_teleporting(client)
    assert (client.x, client.y, client.z) == (10, 11, 40)
    assert [
        packet.phase
        for packet in transport.packets_of_type(client, TeleportTransitionPacket)
    ] == ["start", "arrive"]
    await server.item_runtime.shutdown()


@pytest.mark.asyncio
async def test_shutdown_cleans_active_transition_task(world) -> None:
    """Server shutdown removes active transition reservations and tasks."""

    server = world.server
    client = world.join("tester", x=5, y=6, client_id="u1")
    teleporter = make_teleporter(server, client)
    set_shown_variable(teleporter, "destination", "10, 11, 40")
    server.item_service.add_item(teleporter)
    sleep = ControlledSleep()
    server.item_runtime.teleport._sleep = sleep

    await use_item(server, client, teleporter)
    await sleep.wait_for_call(1)
    await server.item_runtime.shutdown()

    assert not server.item_runtime.is_teleporting(client)
    assert server.item_runtime.teleport._tasks == {}


@pytest.mark.asyncio
async def test_transition_captures_destination_and_cancels_on_task_failure(
    world,
) -> None:
    """A task failure sends cancel and keeps the endpoint already reached."""

    server, transport = world.server, world.transport
    client = world.join("tester", x=5, y=6, client_id="u1")
    teleporter = make_teleporter(server, client)
    set_shown_variable(teleporter, "destination", "10, 11, 40")
    server.item_service.add_item(teleporter)

    calls = 0

    async def sleep_with_failure(_seconds: float) -> None:
        nonlocal calls
        calls += 1
        if calls == 2:
            raise RuntimeError("injected transition failure")

    server.item_runtime.teleport._sleep = sleep_with_failure
    await use_item(server, client, teleporter)
    await _wait_for_transition_end(server, client)

    assert (client.x, client.y, client.z) == (10, 11, 40)
    phases = [
        packet.phase
        for packet in transport.packets_of_type(client, TeleportTransitionPacket)
    ]
    assert phases == ["start", "arrive", "cancel"]
    assert not server.item_runtime.is_teleporting(client)


@pytest.mark.asyncio
async def test_fade_plans_destination_before_start_and_cancel_withdraws_it(
    world,
) -> None:
    """Destination sources are planned while the origin fades, then released."""

    server, transport = world.server, world.transport
    client = world.join("tester", x=5, y=6, z=0)
    teleporter = make_teleporter(server, client)
    set_shown_variable(teleporter, "destination", "30, 30, 40")
    server.item_service.add_item(teleporter)
    landing = server.item_service.default_item(client, "radio_station")
    landing.x, landing.y, landing.z = 32, 30, 40
    landing.params.update(emitSound="/sounds/test.ogg", emitRange=15)
    server.item_service.add_item(landing)
    source = item_source_id(landing.id)
    server.world_acoustics.project(client, object())
    assert source not in server.world_acoustics.entries[client.id]
    sleep = ControlledSleep()
    server.item_runtime.teleport._sleep = sleep

    await use_item(server, client, teleporter)
    packets = transport.packets_to(client)
    start = transport.last_packet_of_type(client, TeleportTransitionPacket)
    plans = [
        p
        for p in packets[: packets.index(start)]
        if isinstance(p, WorldAcousticsPacket)
    ]
    assert [source.id for plan in plans for source in plan.upserts] == [source]
    assert [plan.preparedIds for plan in plans] == [[source]]
    assert (client.x, client.y, client.z) == (5, 6, 0)

    await sleep.wait_for_call(1)
    server.platform_service.platforms.pop("second-floor")
    sleep.release_next()
    await _wait_for_transition_end(server, client)
    assert (
        transport.last_packet_of_type(client, TeleportTransitionPacket).phase
        == "cancel"
    )
    assert (
        source in transport.last_packet_of_type(client, WorldAcousticsPacket).removedIds
    )
    assert source not in server.world_acoustics.entries[client.id]
    assert client.id not in server.world_acoustics.routes
