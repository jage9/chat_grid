"""One canonical movement event supplies the recording and presentation to every client."""

import asyncio
import json
from pathlib import Path

import pytest

from app.models import (
    WorldSoundPacket,
    BroadcastPositionPacket,
    FootstepSet,
    Incline,
    Platform,
)
from app.motion_audio import incline_departure_sounds, landing_sounds


@pytest.mark.parametrize("length", [0, 1])
def test_one_step_incline_plays_each_landings_own_surface(world, monkeypatch, length):
    server = world.server
    monkeypatch.setattr(
        server.platform_service,
        "footstep_sets",
        [
            FootstepSet(
                id="default", title="Default", urls=["/sounds/steps/default/one.ogg"]
            ),
            FootstepSet(
                id="stone", title="Stone", urls=["/sounds/steps/stone/one.ogg"]
            ),
            FootstepSet(id="wood", title="Wood", urls=["/sounds/steps/wood/one.ogg"]),
        ],
    )
    server.platform_service.platforms["ground"].footstepSet = "stone"
    flight = Incline(
        id="flight",
        name="Stair",
        startX=1,
        startY=0,
        startZ=0,
        direction="east",
        length=length,
        heightChangeTenths=20,
    )
    server.incline_service.inclines[flight.id] = flight
    server.platform_service.platforms["landing"] = Platform(
        id="landing",
        name="Landing",
        startX=flight.endX,
        endX=flight.endX,
        startY=0,
        endY=0,
        z=2,
        footstepSet="wood",
    )
    actor = world.join("Walker", x=1, y=0)
    departure = incline_departure_sounds(server, actor)
    assert [(p.sound, p.x, p.y, p.z, p.acousticZoneId) for p in departure] == [
        ("/sounds/steps/stone/one.ogg", 1, 0, 0, "floor:0")
    ]
    origin = (actor.x, actor.y, actor.z)
    actor.x, actor.z = flight.endX, 2
    landing = landing_sounds(server, actor, origin, walking=True)
    assert [(p.sound, p.x, p.y, p.z, p.acousticZoneId) for p in landing] == [
        ("/sounds/steps/wood/one.ogg", flight.endX, 0, 2, "floor:2")
    ]
    assert all(p.localFeedback and p.actorId == actor.id for p in departure + landing)
    origin = (actor.x, actor.y, actor.z)
    assert (
        incline_departure_sounds(server, actor)[0].sound == "/sounds/steps/wood/one.ogg"
    )
    actor.x, actor.z = 1, 0
    assert (
        landing_sounds(server, actor, origin, walking=True)[0].sound
        == "/sounds/steps/stone/one.ogg"
    )


def test_incline_departure_stays_silent_between_landings(world):
    server = world.server
    flight = Incline(
        id="flight",
        name="Ramp",
        startX=1,
        startY=0,
        startZ=0,
        direction="east",
        length=2,
        heightChangeTenths=1,
    )
    server.incline_service.inclines[flight.id] = flight
    actor = world.join("Walker", x=2, y=0, incline_id=flight.id)
    assert server.platform_service.contains(actor.x, actor.y, actor.z)
    assert server.incline_service.position(actor) is not None
    assert incline_departure_sounds(server, actor) == []


def test_missing_surface_recording_uses_the_grids_default_set(make_world, tmp_path):
    sounds = tmp_path / "steps"
    (sounds / "default").mkdir(parents=True)
    (sounds / "default" / "fallback.ogg").write_bytes(b"fixture")
    world = make_world(footstep_sounds_dir=sounds)
    actor = world.join("Walker", x=2, y=0)
    world.server.platform_service.platforms["ground"].footstepSet = "retired"
    events = landing_sounds(world.server, actor, (1, 0, 0), walking=True)
    assert [event.sound for event in events] == ["/sounds/steps/default/fallback.ogg"]
    assert not landing_sounds(world.server, actor, (1, 0, 0), walking=False)
    assert not landing_sounds(world.server, actor, (2, 0, 0), walking=True)


async def test_empty_server_index_publishes_the_bundled_fallback_to_actor_and_observer(
    make_world, tmp_path
):
    world = make_world(footstep_sounds_dir=tmp_path / "missing-steps")
    actor = world.join("Walker", x=1, y=0)
    observer = world.join("Listener", x=0, y=0)
    assert all(not entry.urls for entry in world.server.platform_service.footstep_sets)
    expected = "/sounds/steps/default/step-1.ogg"
    assert (
        Path(__file__).parents[2] / "client/public" / expected.lstrip("/")
    ).is_file()
    await world.server._handle_message(actor, json.dumps(dict(type="move", dx=1, dy=0)))
    for listener in (actor, observer):
        packet = world.transport.last_packet_of_type(listener, WorldSoundPacket)
        assert packet.sound == expected
        assert packet.actorId == actor.id and packet.localFeedback
        assert (packet.x, packet.y, packet.z) == (2, 0, 0)


async def test_step_sound_keeps_the_acknowledged_landing_while_delivery_yields(
    world, monkeypatch
):
    actor = world.join("Walker", x=1, y=0)
    monkeypatch.setattr(
        world.server.platform_service,
        "footstep_sets",
        [
            FootstepSet(
                id="default", title="Default", urls=["/sounds/steps/default/one.ogg"]
            )
        ],
    )
    original = world.transport.deliver

    async def deliver(client, packet):
        result = await original(client, packet)
        if client is actor and isinstance(packet, BroadcastPositionPacket):
            actor.x = 17
        return result

    monkeypatch.setattr(world.transport, "deliver", deliver)
    await world.server._handle_message(actor, json.dumps(dict(type="move", dx=1, dy=0)))
    sound = world.transport.last_packet_of_type(actor, WorldSoundPacket)
    assert (sound.x, sound.y, sound.z) == (2, 0, 0)


async def test_actor_and_fast_observer_receive_step_before_a_slow_observer_resumes(
    world, monkeypatch
):
    actor = world.join("Walker", x=1, y=0)
    fast = world.join("Ready")
    slow = world.join("Stalled")
    resume = asyncio.Event()
    fast_finished = asyncio.Event()
    world.transport.clear()
    original = world.transport.deliver

    async def deliver(client, packet):
        if client is slow and isinstance(packet, BroadcastPositionPacket):
            await resume.wait()
        delivered = await original(client, packet)
        if (
            isinstance(packet, WorldSoundPacket)
            and world.transport.packets_of_type(actor, WorldSoundPacket)
            and world.transport.packets_of_type(fast, WorldSoundPacket)
        ):
            fast_finished.set()
        return delivered

    monkeypatch.setattr(world.transport, "deliver", deliver)
    moving = asyncio.create_task(
        world.server._handle_message(actor, json.dumps(dict(type="move", dx=1, dy=0)))
    )
    try:
        await asyncio.wait_for(fast_finished.wait(), timeout=1)
        assert not world.transport.packets_of_type(slow, WorldSoundPacket)
    finally:
        resume.set()
        await moving
    for recipient in (actor, fast, slow):
        movement = [
            message
            for message in world.transport.packets_to(recipient)
            if isinstance(message, (BroadcastPositionPacket, WorldSoundPacket))
        ]
        assert [type(message) for message in movement] == [
            BroadcastPositionPacket,
            WorldSoundPacket,
        ]


async def test_grid_selects_surface_entrance_and_boarding_without_rescanning(
    make_world, tmp_path, monkeypatch
):
    sounds = tmp_path / "steps"
    (sounds / "custom").mkdir(parents=True)
    (sounds / "custom" / "one.ogg").write_bytes(b"fixture")
    world = make_world(footstep_sounds_dir=sounds)
    server = world.server
    server.platform_service.platforms["ground"].footstepSet = "custom"
    actor = world.join("Rider", client_id="self", x=1, y=0)
    observer = world.join("Observer", x=0, y=0)
    now = [100000]
    monkeypatch.setattr(server.item_service, "now_ms", lambda: now[0])
    server.travelator_runtime.now_ms = lambda: now[0]
    cases = json.loads(
        (
            Path(__file__).parents[2] / "client/src/audio/movementSounds.fixture.json"
        ).read_text()
    )
    server.travelator_service.add(
        dict(name="Belt", startX=3, startY=0, endX=8, endY=0, floorZ=0)
    )

    async def walk(dx=1):
        now[0] += 1000
        await server._handle_message(actor, json.dumps(dict(type="move", dx=dx, dy=0)))

    await walk()
    sample = world.transport.last_packet_of_type(actor, WorldSoundPacket)
    assert sample.model_dump(exclude_none=True) == {
        **cases["step"],
        "localFeedback": True,
    }
    assert world.transport.last_packet_of_type(observer, WorldSoundPacket) == sample

    def rescan(*args, **kwargs):
        raise AssertionError("Footstep catalog must stay cached between movements")

    monkeypatch.setattr("app.platform_service.discover_footstep_sets", rescan)
    await walk()
    assert (
        world.transport.last_packet_of_type(actor, WorldSoundPacket).model_dump(
            exclude_none=True
        )
        == cases["entrance"]
    )
    await walk()
    assert (
        world.transport.last_packet_of_type(actor, WorldSoundPacket).model_dump(
            exclude_none=True
        )
        == cases["boarding"]
    )
    count = len(world.transport.packets_of_type(actor, WorldSoundPacket))
    await walk(0)
    assert len(world.transport.packets_of_type(actor, WorldSoundPacket)) == count
    now[0] += 100
    await server.travelator_runtime.tick()
    assert len(world.transport.packets_of_type(actor, WorldSoundPacket)) == count


async def test_teleport_arrival_uses_server_entrance_event(make_world):
    world = make_world()
    actor = world.join("Rider", x=1, y=0)
    server = world.server
    server.travelator_service.add(
        dict(name="Belt", startX=3, startY=0, endX=8, endY=0, floorZ=0)
    )

    async def instant_sleep(seconds):
        await asyncio.sleep(0)

    runtime = server.item_runtime.teleport
    runtime._sleep = instant_sleep
    assert await runtime.begin(actor, (3, 0, 0))
    await asyncio.gather(*runtime._tasks.values())
    sounds = world.transport.packets_of_type(actor, WorldSoundPacket)
    assert [packet.sound for packet in sounds] == [
        "/sounds/travelator_entrance.ogg",
        "/sounds/teleport.ogg",
    ]
