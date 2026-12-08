"""Real item producers use geometric admission even while their path is silent."""

import asyncio
import json
from datetime import datetime

from app.models import (
    ItemClockAnnouncePacket,
    ItemUseSoundPacket,
    StructureRemovePacket,
    WallDoor,
    DoorActionResultPacket,
    WorldAcousticsPacket,
)
from app.acoustic_zones import client_position_packet
from app.items.types.elevator.runtime import set_elevator_membership
from app.runtime_tasks import RuntimeTasks
from app.spatial_volumes import Bounds
from app.world_audio_sources import item_sources

from .test_item_rules import usable_rules


async def test_radio_refresh_runs_for_closed_cabin_listener_before_opening(
    make_world, monkeypatch
):
    world = make_world(
        structure_presets={
            "solid": {"title": "Solid", "movementBlocked": True, "soundTransmission": 0}
        }
    )
    listener = world.join("Listener", x=0, y=0)
    cabin = world.server.item_service.default_item(listener, "elevator")
    cabin.params.update(state="idle", currentZ=0)
    world.server.item_service.add_item(cabin)
    set_elevator_membership(listener, cabin.id)
    radio = world.server.item_service.default_item(listener, "radio_station")
    radio.x = 2
    radio.params.update(
        emitSound="http://example.com/stream", enabled=True, emitRange=5
    )
    world.server.item_service.add_item(radio)
    world.server.structure_service.add_wall(
        listener, preset_id="solid", direction="east"
    )
    fetched = []

    def fetch(url):
        fetched.append(url)
        return ("Station", "Song")

    monkeypatch.setattr(
        world.server.item_runtime.runtimes["radio_station"],
        "_fetch_stream_metadata",
        fetch,
    )
    await world.server.item_runtime.runtimes["radio_station"].refresh_once()
    assert fetched == ["http://example.com/stream"]
    assert radio.params["nowPlaying"] == "Song"
    assert world.server.item_runtime.has_listener_in_range(radio)
    projected = world.transport.last_packet_of_type(listener, WorldAcousticsPacket)
    plan = next(
        source for source in projected.upserts if source.id == f"item:{radio.id}:emit"
    )
    assert plan.gain == 0
    assert plan.barriers[0].soundTransmission == 0.25


async def test_timed_clock_starts_behind_closed_zero_door_and_existing_lease_recovers(
    make_world, monkeypatch
):
    wait_started: asyncio.Future[float] = asyncio.get_running_loop().create_future()
    wait_cancelled = asyncio.Event()

    class ClockPoll:
        def now(self) -> float:
            return 0.0

        async def sleep(self, seconds: float) -> None:
            wait_started.set_result(seconds)
            try:
                await asyncio.Future()
            finally:
                wait_cancelled.set()

    monkeypatch.setattr(
        "app.items.timed_capability.RuntimeTasks",
        lambda: RuntimeTasks(clock=ClockPoll()),
    )
    world = make_world(
        structure_presets={
            "solid": {"title": "Solid", "movementBlocked": True, "soundTransmission": 0}
        }
    )
    listener = world.join("Listener", x=0, y=0)
    clock = world.server.item_service.default_item(listener, "clock")
    clock.x = 2
    clock.params.update(topOfHourAnnounce=True, timeZone="UTC")
    world.server.item_service.add_item(clock)
    wall = world.server.structure_service.add_wall(
        listener, preset_id="solid", direction="east"
    )

    wall.doors.append(WallDoor(id="clock-door", offset=0))

    class Noon(datetime):
        @classmethod
        def now(cls, tz=None):
            return cls(2026, 12, 6, 12, 0, 0, tzinfo=tz)

    monkeypatch.setattr("app.items.types.clock.runtime.datetime", Noon)
    hooks = world.server.item_runtime._hooks("clock")
    assert hooks.start is not None
    try:
        started = hooks.start()
        if started is not None:
            await started
        assert await asyncio.wait_for(wait_started, timeout=2) == 1.0
    finally:
        await hooks.shutdown()
    assert wait_cancelled.is_set()
    (event,) = world.transport.packets_of_type(listener, ItemClockAnnouncePacket)
    assert (
        event.sounds
        and event.acousticAdmission == "accepted"
        and event.acousticPlan.gain == 0
    )
    await world.server._handle_message(
        listener,
        json.dumps(
            dict(
                type="world_sound_interest", playbackId=event.playbackId, action="begin"
            )
        ),
    )
    await world.server._handle_message(
        listener,
        json.dumps(
            dict(
                type="door_action",
                structureId=wall.id,
                doorId="clock-door",
                action="interact",
                revision=0,
            )
        ),
    )
    assert world.transport.last_packet_of_type(listener, DoorActionResultPacket).ok
    assert wall.doors[0].isOpen
    updated = world.transport.last_packet_of_type(listener, WorldAcousticsPacket)
    assert (
        next(
            plan for plan in updated.upserts if plan.id == f"sound:{event.playbackId}"
        ).gain
        == 1
    )


async def test_real_item_use_producer_retains_zero_path_until_wall_opens(make_world):
    world = make_world(
        structure_presets={
            "solid": {"title": "Solid", "movementBlocked": True, "soundTransmission": 0}
        }
    )
    listener = world.join("Listener", x=0, y=0)
    actor = world.join("Actor", x=2, y=0)
    item = world.server.item_service.default_item(actor, "widget")
    item.params["rules"] = usable_rules(actor)
    item.params["useSound"] = "/sounds/wall.ogg"
    world.server.item_service.add_item(item)
    wall = world.server.structure_service.add_wall(
        listener, preset_id="solid", direction="east"
    )
    await world.server._handle_message(
        actor, json.dumps(dict(type="item_use", itemId=item.id))
    )
    event = world.transport.last_packet_of_type(listener, ItemUseSoundPacket)
    assert event.acousticAdmission == "accepted" and event.acousticPlan.gain == 0
    await world.server._handle_message(
        listener,
        json.dumps(
            dict(
                type="world_sound_interest", playbackId=event.playbackId, action="begin"
            )
        ),
    )
    world.server.structure_service.remove(wall.id)
    await world.server.delivery.broadcast(
        StructureRemovePacket(type="structure_remove", structureId=wall.id)
    )
    updated = world.transport.last_packet_of_type(listener, WorldAcousticsPacket)
    assert (
        next(
            plan for plan in updated.upserts if plan.id == f"sound:{event.playbackId}"
        ).gain
        == 1
    )


async def test_warm_producer_admission_uses_local_index_and_rechecks_session(
    make_world, monkeypatch
):
    world = make_world()
    local = world.join("Local", x=0, y=0)
    for index in range(1000):
        world.join(str(index), x=100 + index * 100, y=0)
    item = world.server.item_service.default_item(local, "whiteboard")
    item.x = 2
    item.params["emitRange"] = 5
    assert world.server.item_runtime.has_listener_in_range(item)

    class NoScan(dict):
        def values(self):
            raise AssertionError("A warm admission query scanned all clients")

    world.server.clients = NoScan(world.server.clients)
    checked = 0
    original = Bounds.intersects

    def intersects(self, other):
        nonlocal checked
        checked += 1
        return original(self, other)

    monkeypatch.setattr(Bounds, "intersects", intersects)
    assert world.server.item_runtime.has_listener_in_range(item)
    assert checked <= 2
    local.revoked = True
    assert not world.server.item_runtime.has_listener_in_range(item)


async def test_bounded_use_only_source_and_carrier_share_render_admission(make_world):
    world = make_world()
    listener = world.join("Listener", x=21, y=0)
    item = world.server.item_service.default_item(listener, "whiteboard")
    item.x = 0
    item.endX = 20
    item.params["emitRange"] = 2
    assert not item.emitSound
    assert world.server.item_runtime.is_listener_in_range(listener, item)
    assert world.server.item_runtime.has_listener_in_range(item)

    item.carrierId = listener.id
    listener.x = 100
    await world.server.delivery.broadcast(client_position_packet(listener))
    assert world.server.item_runtime.get_sound_source(item) == (100, 0, 0, "floor:0")
    assert world.server.item_runtime.has_listener_in_range(item)


async def test_bounded_clock_producer_uses_nearest_geometry_without_continuous_role(
    make_world,
):
    world = make_world()
    listener = world.join("Listener", x=21, y=0)
    clock = world.server.item_service.default_item(listener, "clock")
    clock.x, clock.endX = 0, 20
    clock.params.update(emitRange=2, emitSound="")
    world.server.item_service.add_item(clock)
    assert not item_sources(clock)
    assert world.server.item_runtime.is_listener_in_range(listener, clock)
    await world.server.item_runtime.runtimes["clock"].broadcast_announcement(
        clock, top_of_hour=True, alarm=False
    )
    event = world.transport.last_packet_of_type(listener, ItemClockAnnouncePacket)
    assert event.acousticAdmission == "accepted"
    assert event.acousticPlan.x == 20
