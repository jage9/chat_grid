"""World Builder elevators: calls, doors, rides, sounds, authoring and conversion."""

from __future__ import annotations

import asyncio
import json
from dataclasses import replace
from pathlib import Path

import pytest

from app.elevator_runtime import OPEN_DOOR
from app.world_readouts import _world_issues
from app.elevator_runtime import (
    DOOR_CLOSE_SOUND_SECONDS,
    DOOR_OPEN_SOUND_SECONDS,
    set_elevator_membership,
)
from app.models import BroadcastPositionPacket, ItemUpsertPacket, WorldSoundPacket
from app.protocol_models.builder import (
    DoorActionsPacket,
    ElevatorAuthoringResultPacket,
    ElevatorUpsertPacket,
)
from app.protocol_models.effects import EffectEditorResultPacket
from app.protocol_models.spaces import (
    Elevator,
    ElevatorStop,
    ElevatorPassengerPacket,
    ElevatorPositionPacket,
    ElevatorResultPacket,
    ElevatorStatusPacket,
    NamedRegion,
)
from app.world_restore import public_world
from app.world_state import _checksums, _counts
from .conftest import make_elevator, stop_at


def runtime_of(world):
    return world.server.elevator_runtime


def current(world, elevator):
    return world.server.elevator_service.elevators[elevator.id]


async def use(world, client, elevator, secondary: bool = False) -> None:
    await world.server._handle_message(
        client,
        json.dumps(
            {"type": "elevator_use", "elevatorId": elevator.id, "secondary": secondary}
        ),
    )


async def choose(world, client, elevator, z: int) -> None:
    await world.server._handle_message(
        client,
        json.dumps(
            {
                "type": "elevator_select_stop",
                "elevatorId": elevator.id,
                "stopId": stop_at(elevator, z),
            }
        ),
    )


def last_result(world, client) -> ElevatorResultPacket:
    return world.transport.last_packet_of_type(client, ElevatorResultPacket)


@pytest.fixture
def no_cycle(world, monkeypatch):
    """Keep the car's timed cycle from running so a test can step it."""
    monkeypatch.setattr(runtime_of(world), "_restart_task", lambda _: None)


@pytest.fixture
def instant(monkeypatch):
    """Finish every runtime wait at once, recording how long each would be."""
    waits: list[float] = []

    async def sleep(seconds: float) -> None:
        waits.append(seconds)

    monkeypatch.setattr(asyncio, "sleep", sleep)
    return waits


# ----- calls, doors and boarding ---------------------------------------------


async def test_use_opens_the_door_then_enters_and_exits(world, no_cycle):
    observer = world.join("Observer", x=11, y=10, z=0)
    client = world.join("Tester", x=10, y=10, z=0)
    elevator = make_elevator(world.server, doorOpenSeconds=8.2)
    live = runtime_of(world).live(elevator.id)

    await use(world, client, elevator)
    assert live.state == "opening" and live.doorOpen is False
    assert client.elevator_id is None
    sounds = world.transport.packets_of_type(observer, WorldSoundPacket)
    assert [s.sound for s in sounds] == [
        "/sounds/elevator_up.ogg",
        "/sounds/elevator_open.ogg",
    ]
    assert all(s.acousticZoneId == "floor:0" and s.acousticPlan.z == 0 for s in sounds)

    await use(world, client, elevator)
    assert last_result(world, client).message == "The Elevator door is opening."
    live.state = "closing"
    await use(world, client, elevator)
    assert last_result(world, client).message == "The Elevator door is closing."

    live.state, live.doorOpen = "door_open", True
    await use(world, client, elevator)
    assert client.elevator_id == elevator.id
    assert live.requestedStopIds == [stop_at(elevator, 40)]
    assert last_result(world, client).message == (
        "You enter Elevator. The door will close in 8.2 seconds."
    )
    events = world.transport.packets_of_type(client, ElevatorStatusPacket)
    assert [e.event for e in events] == ["entered"]
    presence = world.transport.last_packet_of_type(observer, BroadcastPositionPacket)
    assert presence.acousticZoneId == f"elevator:{elevator.id}"

    # Stepping out onto a named stop announces the stop's name.
    world.server.elevator_service.elevators[elevator.id].landing.name = "Lobby"
    await use(world, client, elevator)
    assert client.elevator_id is None
    assert last_result(world, client).message == "You exit Elevator at Lobby."
    exit_presence = world.transport.last_packet_of_type(
        observer, BroadcastPositionPacket
    )
    assert exit_presence.acousticZoneId == "floor:0"


async def test_use_offer_follows_where_the_player_stands(world):
    elevator = make_elevator(world.server)
    client = world.join("Tester", x=10, y=10, z=0)
    assert [t.elevatorId for t in runtime_of(world).available_actions(client)] == [
        elevator.id
    ]
    client.x = 11
    assert runtime_of(world).available_actions(client) == []
    await use(world, client, elevator)
    assert not last_result(world, client).ok
    assert runtime_of(world).live(elevator.id).state == "idle"
    client.x, client.elevator_id = 30, elevator.id
    assert runtime_of(world).available_actions(client)[0].elevatorId == elevator.id


async def test_moving_to_a_stop_pushes_the_elevator_offer(world):
    elevator = make_elevator(world.server)
    client = world.join("Tester", x=11, y=10, z=0)
    await world.server._send_welcome(client)
    await world.server._handle_message(
        client, json.dumps({"type": "move", "dx": -1, "dy": 0})
    )
    offers = world.transport.packets_of_type(client, DoorActionsPacket)
    assert offers and offers[-1].elevators[0].elevatorId == elevator.id


async def test_calls_queue_while_the_car_is_away_moving_or_closing(world, no_cycle):
    ground = world.join("Ground", x=10, y=10, z=0)
    second = world.join("Second", x=10, y=10, z=40)
    elevator = make_elevator(world.server, landing=40)
    live = runtime_of(world).live(elevator.id)

    await use(world, ground, elevator)
    assert live.state == "moving" and live.targetStopId == stop_at(elevator, 0)
    await use(world, second, elevator)
    assert live.requestedStopIds == [stop_at(elevator, 40)]

    other = make_elevator(world.server, x=12, landing=0)
    caller = world.join("Caller", x=12, y=10, z=40)
    other_live = runtime_of(world).live(other.id)
    other_live.state = "closing"
    await use(world, caller, other)
    assert other_live.state == "closing"
    assert other_live.requestedStopIds == [stop_at(other, 40)]
    assert last_result(world, caller).message == "You call Elevator."
    assert runtime_of(world).live(elevator.id).state == "moving"


async def test_away_call_waits_for_the_open_door(world, no_cycle):
    caller = world.join("Caller", x=10, y=10, z=40)
    elevator = make_elevator(world.server)
    live = runtime_of(world).live(elevator.id)
    live.state, live.doorOpen = "door_open", True
    await use(world, caller, elevator)
    assert live.state == "door_open" and live.targetStopId is None
    assert live.requestedStopIds == [stop_at(elevator, 40)]


async def test_riders_choose_unique_stops_in_order(world, no_cycle):
    rider = world.join("Rider", x=10, y=10, z=0)
    other = world.join("Other", x=10, y=10, z=0)
    elevator = make_elevator(world.server, heights=(0, 20, 40))
    live = runtime_of(world).live(elevator.id)
    live.state, live.doorOpen = "door_open", True
    await use(world, rider, elevator)
    await use(world, other, elevator)
    assert live.requestedStopIds == []
    await choose(world, rider, elevator, 40)
    await choose(world, other, elevator, 20)
    await choose(world, other, elevator, 40)
    assert last_result(world, other).message == "That stop is already requested."
    assert live.requestedStopIds == [stop_at(elevator, 40), stop_at(elevator, 20)]
    rider.elevator_id = None
    await choose(world, rider, elevator, 0)
    assert not last_result(world, rider).ok
    rider.elevator_id, rider.permissions = elevator.id, set()
    await choose(world, rider, elevator, 0)
    assert not last_result(world, rider).ok
    assert live.requestedStopIds == [stop_at(elevator, 40), stop_at(elevator, 20)]


async def test_rider_cannot_leave_a_moving_or_opening_car(world, no_cycle):
    client = world.join("Tester", x=10, y=10, z=20)
    elevator = make_elevator(world.server)
    set_elevator_membership(client, elevator.id)
    live = runtime_of(world).live(elevator.id)
    live.state, live.targetStopId = "moving", stop_at(elevator, 40)
    await use(world, client, elevator)
    assert last_result(world, client).message == "The elevator is moving."
    live.state = "arriving"
    await use(world, client, elevator)
    assert last_result(world, client).message == "The Elevator door is opening."
    assert client.elevator_id == elevator.id


async def test_open_air_exit_lands_below_or_keeps_rider_aboard(world, no_cycle):
    rider = world.join("Rider", x=10, y=10, z=80)
    observer = world.join("Observer", x=11, y=10, z=40)
    elevator = make_elevator(world.server, heights=(0, 80), landing=80)
    set_elevator_membership(rider, elevator.id)
    held = world.server.item_service.default_item(rider, "widget")
    held.carrierId = rider.id
    world.server.item_service.add_item(held)
    live = runtime_of(world).live(elevator.id)
    live.state, live.doorOpen = "door_open", True
    await use(world, rider, elevator)
    assert rider.z == held.z == 40 and rider.elevator_id is None
    packet = world.transport.last_packet_of_type(observer, BroadcastPositionPacket)
    assert packet.z == 40 and packet.acousticZoneId == "floor:40"

    low = world.join("Low", x=12, y=10, z=-20)
    pit = make_elevator(world.server, x=12, heights=(-20, -60), landing=-20)
    set_elevator_membership(low, pit.id)
    pit_live = runtime_of(world).live(pit.id)
    pit_live.state, pit_live.doorOpen = "door_open", True
    await use(world, low, pit)
    assert low.z == -20 and low.elevator_id == pit.id
    assert "no platform below" in last_result(world, low).message


@pytest.mark.parametrize(
    ("landing", "state", "target", "expected"),
    [
        (0, "door_open", None, "Elevator is at Ground floor, door open."),
        (40, "idle", None, "Elevator is at Second floor, door closed."),
        (
            0,
            "moving",
            40,
            "Elevator is headed to Second floor, traveling up, from Ground floor.",
        ),
        (
            40,
            "moving",
            0,
            "Elevator is headed to Ground floor, traveling down, from Second floor.",
        ),
    ],
)
async def test_secondary_use_reports_the_car(world, landing, state, target, expected):
    client = world.join("Tester", x=10, y=10, z=landing)
    elevator = make_elevator(world.server, landing=landing)
    live = runtime_of(world).live(elevator.id)
    live.state, live.doorOpen = state, state == "door_open"
    live.targetStopId = stop_at(elevator, target) if target is not None else None
    await use(world, client, elevator, secondary=True)
    assert last_result(world, client).message == expected


async def test_independent_cars_keep_their_own_state(world, no_cycle):
    client = world.join("Tester", x=10, y=10, z=0)
    first = make_elevator(world.server)
    second = make_elevator(world.server, x=20, y=20)
    await use(world, client, first)
    assert runtime_of(world).live(first.id).state == "opening"
    assert runtime_of(world).live(second.id).state == "idle"


@pytest.mark.parametrize(
    ("queue", "direction"),
    [([], "up"), ([20, -10, 40], "down"), ([40, -10], "up")],
)
async def test_middle_stop_chime_follows_the_next_request(
    world, no_cycle, queue, direction
):
    client = world.join("Tester", x=10, y=10, z=20)
    elevator = make_elevator(world.server, heights=(-10, 20, 40), landing=20)
    rider = world.join("Rider", x=10, y=10, z=20)
    set_elevator_membership(rider, elevator.id)
    live = runtime_of(world).live(elevator.id)
    live.requestedStopIds = [stop_at(elevator, z) for z in queue]
    await use(world, client, elevator)
    for listener in (client, rider):
        sounds = world.transport.packets_of_type(listener, WorldSoundPacket)
        assert [s.sound for s in sounds] == [
            f"/sounds/elevator_{direction}.ogg",
            "/sounds/elevator_open.ogg",
        ]
        # Riders hear the chime and the door in the cabin, unmuffled by its door.
        zone = f"elevator:{elevator.id}" if listener is rider else "floor:20"
        assert [s.acousticZoneId for s in sounds] == [zone, zone]
    assert live.requestedStopIds == [stop_at(elevator, z) for z in queue]


# ----- the timed cycle ---------------------------------------------------------


async def test_trip_moves_riders_and_carried_items_without_item_packets(world, instant):
    observer = world.join("Observer", x=11, y=10, z=40)
    client = world.join("Tester", x=10, y=10, z=0)
    elevator = make_elevator(world.server)
    set_elevator_membership(client, elevator.id)
    held = []
    for _ in range(3):
        item = world.server.item_service.default_item(client, "widget")
        item.carrierId = client.id
        world.server.item_service.add_item(item)
        held.append(item)
    live = runtime_of(world).live(elevator.id)
    live.state, live.targetStopId = "moving", stop_at(elevator, 40)

    await runtime_of(world).run_cycle(elevator.id)

    assert current(world, elevator).landingStopId == stop_at(elevator, 40)
    assert live.state == "idle"
    assert client.z == 40 and client.elevator_id == elevator.id
    assert all(item.z == 40 for item in held)
    assert not world.transport.packets_of_type(observer, ItemUpsertPacket)
    late = world.join("Late", x=12, y=10, z=40)
    await world.server._send_welcome(late)
    snapshot = {i["id"]: i for i in public_world(world.server)["items"]}
    assert all(snapshot[item.id]["z"] == 40 for item in held)
    arrival = next(
        p
        for p in world.transport.packets_of_type(client, ElevatorStatusPacket)
        if p.event == "arrived"
    )
    assert arrival.message == "Elevator arrives at Second floor. The door opens."
    sounds = world.transport.packets_of_type(observer, WorldSoundPacket)
    assert [s.sound for s in sounds] == [
        "/sounds/elevator_down.ogg",
        "/sounds/elevator_open.ogg",
        "/sounds/elevator_close.ogg",
    ]
    assert all(
        (s.x, s.y, s.z, s.acousticZoneId) == (10, 10, 40, "floor:40") for s in sounds
    )
    assert DOOR_OPEN_SOUND_SECONDS in instant and DOOR_CLOSE_SOUND_SECONDS in instant
    packets = world.transport.packets_to(client)
    landing = next(
        p for p in packets if isinstance(p, BroadcastPositionPacket) and p.z == 40
    )
    chime = next(p for p in packets if isinstance(p, WorldSoundPacket))
    assert packets.index(landing) < packets.index(chime) < packets.index(arrival)


async def test_cabin_travel_fires_step_triggers_only_where_the_rider_leaves(
    world, instant, no_cycle
):
    from .test_item_rules import chat, rule, say
    from .test_step_triggers import placed

    client = world.join("Rider", x=10, y=10, z=0)
    elevator = make_elevator(world.server, heights=(0, 40, 80))
    await placed(world, client, 10, 10, 40, [rule([say("landed")], when="stepped_on")])
    live = runtime_of(world).live(elevator.id)
    live.state, live.doorOpen = "door_open", True
    await use(world, client, elevator)
    assert client.elevator_id == elevator.id
    live.state, live.doorOpen = "moving", False
    live.targetStopId = stop_at(elevator, 80)

    await runtime_of(world).run_cycle(elevator.id)
    await world.server.item_runtime.rules.settle()
    # Passing the trigger's floor inside the car does nothing.
    assert client.z == 80 and chat(world, client) == []

    # Leaving into the open air at 80 lands on the platform at 40.
    live.state, live.doorOpen = "door_open", True
    await use(world, client, elevator)
    await world.server.item_runtime.rules.settle()
    assert (client.elevator_id, client.z) == (None, 40)
    assert chat(world, client) == ["landed"]


async def test_travel_time_follows_distance_and_speed(world, instant):
    elevator = make_elevator(world.server, heights=(-40, 0, 40), speed=10)
    runtime = runtime_of(world)
    stops = {s.z: s for s in elevator.stops}
    await runtime._travel(elevator, stops[0], stops[40])
    assert sum(instant) == pytest.approx(4)
    instant.clear()
    await runtime._travel(elevator, stops[40], stops[-40])
    assert sum(instant) == pytest.approx(8)


async def test_door_timing_uses_the_elevators_settings(world, instant):
    elevator = make_elevator(world.server, doorOpenSeconds=7.5)
    live = runtime_of(world).live(elevator.id)
    live.state, live.doorOpen = "door_open", True
    await runtime_of(world).run_cycle(elevator.id)
    assert instant[:2] == [7.5, DOOR_CLOSE_SOUND_SECONDS]
    assert live.state == "idle"


async def test_closing_sound_finishes_before_travel(world, instant, monkeypatch):
    elevator = make_elevator(world.server)
    live = runtime_of(world).live(elevator.id)
    live.state = "closing"
    live.requestedStopIds = [stop_at(elevator, 40)]

    async def stop_at_travel(*_args) -> None:
        assert instant == [DOOR_CLOSE_SOUND_SECONDS]
        raise asyncio.CancelledError

    monkeypatch.setattr(runtime_of(world), "_travel", stop_at_travel)
    await runtime_of(world).run_cycle(elevator.id)
    assert live.state == "moving"


@pytest.mark.parametrize(("origin", "destination"), [(0, 80), (80, 0)])
async def test_passing_car_is_heard_at_its_height_without_moving_its_landing(
    world, instant, origin, destination
):
    from app.models import WorldAcousticsPacket

    rider = world.join("Rider", x=10, y=10, z=origin)
    listener = world.join("Listener", x=12, y=10, z=40)
    await world.server._send_welcome(listener)
    elevator = make_elevator(world.server, heights=(0, 40, 80), landing=origin)
    set_elevator_membership(rider, elevator.id)
    stops = {s.z: s for s in elevator.stops}
    await runtime_of(world)._travel(elevator, stops[origin], stops[destination])
    heights = [
        p.z for p in world.transport.packets_of_type(rider, ElevatorPositionPacket)
    ]
    assert heights == sorted(heights, reverse=destination < origin)
    assert any(abs(z - 40) <= 2 for z in heights) and rider.z == heights[-1]
    assert current(world, elevator).landing.z == origin
    assert world.server.elevator_service.dump_state()[0]["landingStopId"] == (
        stop_at(elevator, origin)
    )
    cabins = [
        source
        for packet in world.transport.packets_of_type(listener, WorldAcousticsPacket)
        for source in packet.upserts
        if source.id == f"elevator:{elevator.id}:cabin"
    ]
    assert any(abs(source.z - 40) <= 2 for source in cabins)
    assert cabins[-1].barriers[0].soundTransmission == 0.25


async def test_late_join_samples_the_door_phase(world, no_cycle):
    rider = world.join("Rider", x=10, y=10, z=0)
    runtime = runtime_of(world)
    clock = [10000]
    runtime.callbacks = runtime.callbacks.__class__(
        **{**runtime.callbacks.__dict__, "now_ms": lambda: clock[0]}
    )
    elevator = make_elevator(world.server)
    await use(world, rider, elevator)
    clock[0] += 1200
    phase = public_world(world.server)["elevators"][0]["live"]["acousticPhase"]
    assert phase == dict(id=10000, state="opening", elapsedMs=1200, durationMs=2563.107)


async def test_failed_cycle_parks_the_car_and_lands_riders(world):
    rider = world.join("Rider", x=10, y=10, z=70)
    elevator = make_elevator(world.server, heights=(0, 80), landing=80)
    set_elevator_membership(rider, elevator.id)
    runtime_of(world).live(elevator.id).state = "moving"
    await runtime_of(world)._return_to_idle(elevator.id)
    assert rider.elevator_id is None and rider.z == 40
    packet = world.transport.last_packet_of_type(rider, ElevatorStatusPacket)
    assert (
        packet.event == "exited"
        and "stopped unexpectedly. You are at " in packet.message
    )
    assert runtime_of(world).live(elevator.id).state == "idle"


async def test_passenger_notices_reach_the_cabin_and_doorway_once(world, no_cycle):
    rider = world.join("Rider", x=10, y=10, z=0)
    cabin = world.join("Cabin", x=10, y=10, z=0)
    landing = world.join("Landing", x=30, y=10, z=0)
    far = world.join("Far", x=31, y=10, z=0)
    below = world.join("Below", x=10, y=10, z=40)
    elevator = make_elevator(world.server)
    set_elevator_membership(cabin, elevator.id)
    live = runtime_of(world).live(elevator.id)
    live.state, live.doorOpen = "door_open", True
    await use(world, rider, elevator)
    await use(world, rider, elevator)
    for listener in (cabin, landing):
        notices = world.transport.packets_of_type(listener, ElevatorPassengerPacket)
        assert [n.message for n in notices] == [
            "Rider entered Elevator.",
            "Rider left Elevator.",
        ]
    for listener in (rider, far, below):
        assert not world.transport.packets_of_type(listener, ElevatorPassengerPacket)


# ----- disconnect, saving and restore -----------------------------------------


async def test_disconnecting_rider_is_saved_at_the_last_landing(world, monkeypatch):
    rider = world.join("Rider", x=10, y=10, z=60, facing_deg=225)
    elevator = make_elevator(world.server, heights=(0, 60), landing=60)
    set_elevator_membership(rider, elevator.id)
    saved = []
    monkeypatch.setattr(
        world.server.auth_service, "set_last_position", lambda *a: saved.append(a)
    )
    world.server._persist_client_position(rider, force=True)
    assert saved == [(rider.user_id, 10, 10, 40, 225)]
    runtime_of(world).prepare_disconnect(rider)
    assert (rider.z, rider.elevator_id) == (40, None)


def test_saved_elevators_restart_parked_with_settings(make_world, tmp_path):
    path = tmp_path / "items.json"
    world = make_world(state_file=path)
    elevator = make_elevator(
        world.server, heights=(-20, 10, 70), landing=10, speed=15, emitSound="hum"
    )
    world.server.elevator_service.save_state()
    restarted = make_world(state_file=path).server
    loaded = restarted.elevator_service.elevators[elevator.id]
    assert [s.z for s in loaded.stops] == [-20, 10, 70]
    assert loaded.landing.z == 10 and loaded.speed == 15 and loaded.emitSound == "hum"
    assert restarted.elevator_runtime.live(elevator.id).state == "idle"


# ----- World Builder authoring ------------------------------------------------


async def author(world, client, **fields) -> ElevatorAuthoringResultPacket:
    await world.server._handle_message(
        client, json.dumps({"type": "elevator_authoring", "requestId": "r", **fields})
    )
    return world.transport.last_packet_of_type(client, ElevatorAuthoringResultPacket)


async def test_builder_creates_and_edits_an_elevator(world):
    builder = world.join("Builder", x=10, y=10, z=40)
    draft = await author(world, builder, action="new")
    assert draft.ok
    rows = {row["id"]: row for row in draft.fields}
    assert "stops" not in rows  # The stop list opens once the elevator is saved.
    assert "emitVolume" not in rows  # Hidden until a sound is chosen.
    # A draft ends with the row that creates it; delete is for saved elevators.
    assert draft.fields[-1]["id"] == "create" and "delete" not in rows
    created = await author(world, builder, action="create", draft=draft.draft)
    assert created.ok
    elevator = world.server.elevator_service.elevators[created.elevatorId]
    listed = world.transport.last_packet_of_type(builder, ElevatorUpsertPacket)
    assert listed.elevator.listEntry["label"] == "Elevator, 1 stop"
    # One stop where the builder stands, parked there, named by the floor.
    assert [(s.x, s.y, s.z, s.name) for s in elevator.stops] == [(10, 10, 40, "")]
    assert elevator.landing.z == 40
    upsert = world.transport.last_packet_of_type(builder, ElevatorUpsertPacket)
    assert upsert.elevator.live.state == "idle"

    keep = stop_at(elevator, 40)
    builder.z = 80
    added = await edit_stops(world, builder, elevator, action="add")
    assert added.ok
    elevator = current(world, elevator)
    assert [s.z for s in elevator.stops] == [40, 80]
    listed = world.transport.last_packet_of_type(builder, ElevatorUpsertPacket)
    assert listed.elevator.listEntry["label"] == "Elevator, 2 stops"
    assert stop_at(elevator, 40) == keep
    result = await author(world, builder, action="inspect", elevatorId=elevator.id)

    result = await author(
        world,
        builder,
        action="set",
        elevatorId=elevator.id,
        field="speed",
        operation="next",
        expectedRevision=result.revision,
    )
    assert result.ok and current(world, elevator).speed == pytest.approx(10.1)


async def test_elevator_sound_is_a_playable_library_sound_and_follows_replace_all(
    make_world, tmp_path
):
    from app.builder_authoring import revision

    from .test_item_playback import playlist
    from .test_sound_library import audio_bytes, request, upload

    world = make_world(state_file=tmp_path / "items.json")
    builder = world.join("Builder", x=10, y=10, z=0)
    elevator = make_elevator(world.server)
    hum = (await upload(world, builder, audio_bytes())).soundId

    async def choose_sound(value):
        return await author(
            world,
            builder,
            action="set",
            elevatorId=elevator.id,
            field="emitSound",
            value=value,
            expectedRevision=revision(current(world, elevator)),
        )

    refused = await choose_sound(playlist(world))
    assert not refused.ok
    assert refused.message == "Choose a recording or live stream for this elevator."
    link = await choose_sound("https://audio.example/hum.ogg")
    assert not link.ok and "sound library" in link.message
    assert current(world, elevator).emitSound == ""

    async def shown() -> dict:
        fields = (
            await author(world, builder, action="inspect", elevatorId=elevator.id)
        ).fields
        return next(row for row in fields or [] if row["id"] == "emitSound")

    assert "displayValue" not in await shown()
    assert (await choose_sound(f"sound:{hum}")).ok
    # The builder reads a chosen sound by its library name, keeping the reference.
    row = await shown()
    assert row["value"] == f"sound:{hum}"
    assert row["displayValue"] == world.server.sound_library.find(hum).name

    # The library counts the elevator as a use and Replace all reaches it.
    removed = await request(world, builder, "remove", soundId=hum)
    assert not removed.ok and "used by 1" in removed.message
    replaced = await request(
        world, builder, "replace_all", soundId=hum, replacementId="builtin-roll"
    )
    assert replaced.ok and replaced.message == "Replaced 1 sound assignment."
    assert current(world, elevator).emitSound == "sound:builtin-roll"
    upsert = world.transport.last_packet_of_type(builder, ElevatorUpsertPacket)
    assert upsert.elevator.emitSound == "sound:builtin-roll"
    world.server.elevator_service.elevators[elevator.id].emitSound = "sound:gone"
    assert (await shown())["displayValue"] == "Missing sound"


async def test_stop_edits_wait_for_a_parked_empty_car(world):
    builder = world.join("Builder", x=10, y=10, z=0)
    elevator = make_elevator(world.server)
    inspect = await author(world, builder, action="inspect", elevatorId=elevator.id)
    live = runtime_of(world).live(elevator.id)
    for busy in ("moving", "calls", "rider"):
        live.state = "moving" if busy == "moving" else "idle"
        live.requestedStopIds = [stop_at(elevator, 40)] if busy == "calls" else []
        builder.elevator_id = elevator.id if busy == "rider" else None
        builder.z = 20
        result = await edit_stops(world, builder, elevator, action="add")
        assert result.message == (
            "Stops can only be changed while the elevator is idle, empty, and has no pending calls."
        )
    assert [s.z for s in current(world, elevator).stops] == [0, 40]
    builder.elevator_id = None
    live.requestedStopIds = []
    name = await author(
        world,
        builder,
        action="set",
        elevatorId=elevator.id,
        field="name",
        value="Lift",
        expectedRevision=inspect.revision,
    )
    assert name.ok


async def test_authoring_needs_permission(world):
    visitor = world.join("Visitor", x=10, y=10, z=0, permissions={"item.use"})
    result = await author(world, visitor, action="new")
    assert not result.ok and not world.server.elevator_service.elevators


async def test_unsupported_stops_are_saved_and_listed_in_world_issues(world):
    builder = world.join("Builder", x=10, y=10, z=500)
    draft = await author(world, builder, action="new")
    draft.draft["stops"] = [
        {**stop, "z": z} for stop, z in zip(draft.draft["stops"], (500, 900))
    ]
    draft.draft["landingStopId"] = draft.draft["stops"][0]["id"]
    created = await author(world, builder, action="create", draft=draft.draft)
    assert created.ok and "World issues" in created.message
    assert any(
        "no stop on a platform" in issue for issue in _world_issues(world.server)
    )


def test_each_stop_without_a_platform_is_listed(world):
    elevator = make_elevator(world.server, x=10, y=10, heights=(0, 1000, 2000))
    issues = [i for i in _world_issues(world.server) if elevator.name in i]
    # Ground has a platform; the upper stops open into the air.
    assert len(issues) == 2
    assert "10, 10, 1000" in issues[0] and "10, 10, 2000" in issues[1]


async def test_elevators_cannot_share_a_stop(world):
    make_elevator(world.server)
    with pytest.raises(ValueError, match="share a stop"):
        make_elevator(world.server, heights=(40, 80), landing=40)


# ----- converting elevators saved as items -----------------------------------


def legacy_record(**params) -> dict:
    return {
        "id": "elevator-1",
        "type": "elevator",
        "title": "Old lift",
        "x": 10,
        "y": 10,
        "z": 0,
        "createdBy": "u1",
        "createdAt": 1,
        "updatedAt": 2,
        "version": 3,
        "params": {
            "floorZs": [0, 40, 80],
            "currentZ": 40,
            "state": "moving",
            "requestedZs": [80],
            "speed": 12.5,
            "doorOpenSeconds": 3,
            "emitSound": "sounds/hum.ogg",
            "emitVolume": 60,
            **params,
        },
    }


def test_saved_elevator_items_become_world_builder_elevators(make_world, tmp_path):
    path = tmp_path / "items.json"
    path.write_text(json.dumps([legacy_record()]), encoding="utf-8")
    server = make_world(state_file=path).server
    assert "elevator-1" not in server.items
    elevator = server.elevator_service.elevators["elevator-1"]
    assert elevator.name == "Old lift"
    assert [(s.x, s.y, s.z) for s in elevator.stops] == [
        (10, 10, 0),
        (10, 10, 40),
        (10, 10, 80),
    ]
    assert elevator.landing.z == 40
    assert (elevator.speed, elevator.doorOpenSeconds) == (12.5, 3)
    assert (elevator.emitSound, elevator.emitVolume) == ("sounds/hum.ogg", 60)
    assert json.loads(path.read_text(encoding="utf-8")) == []
    stops = [s.id for s in elevator.stops]
    again = make_world(state_file=path).server.elevator_service.elevators
    assert [s.id for s in again["elevator-1"].stops] == stops


def test_unconvertible_elevator_is_kept_and_reported_until_it_converts(
    make_world, tmp_path
):
    path = tmp_path / "items.json"
    clash = legacy_record()
    clash["id"] = "elevator-2"
    path.write_text(json.dumps([legacy_record(), clash]), encoding="utf-8")
    server = make_world(state_file=path).server
    assert list(server.elevator_service.elevators) == ["elevator-1"]
    assert any("Old lift" in i and "could not" in i for i in _world_issues(server))
    # The original record stays saved, and is reported again after a restart.
    assert [r["id"] for r in json.loads(path.read_text("utf-8"))] == ["elevator-2"]
    server = make_world(state_file=path).server
    assert any("Old lift" in i and "could not" in i for i in _world_issues(server))

    # Once the clash is gone it converts on the next start.
    server.elevator_service.remove("elevator-1")
    server.elevator_service.save_state()
    server = make_world(state_file=path).server
    assert list(server.elevator_service.elevators) == ["elevator-2"]
    assert not any("could not" in issue for issue in _world_issues(server))
    assert json.loads(path.read_text("utf-8")) == []


def test_a_checkpoint_whose_elevator_cannot_convert_is_left_as_it_was(
    make_world, tmp_path
):
    path = tmp_path / "items.json"
    world = make_world(state_file=path)
    make_elevator(world.server, x=10, y=10, heights=(0, 40))
    store = world.server.world_store
    checkpoint = store.capture("Before", "owner")
    directory = store.root / checkpoint["id"]
    items_file = directory / store.datasets["items"].filename
    items = json.loads(items_file.read_text("utf-8")) + [legacy_record()]
    items_file.write_text(json.dumps(items), encoding="utf-8")
    manifest = json.loads((directory / "manifest.json").read_text("utf-8"))
    data = {
        name: json.loads((directory / store.datasets[name].filename).read_text("utf-8"))
        for name in manifest["checksums"]
    }
    manifest["checksums"], manifest["counts"] = _checksums(data), _counts(data)
    (directory / "manifest.json").write_text(json.dumps(manifest), encoding="utf-8")
    before = {f.name: f.read_bytes() for f in directory.iterdir()}

    restarted = make_world(state_file=path).server
    assert {f.name: f.read_bytes() for f in directory.iterdir()} == before
    assert not (Path(restarted.world_store.root) / ".pre-migration").exists()
    assert any(
        "checkpoint Before" in issue and "Old lift" in issue
        for issue in _world_issues(restarted)
    )


def test_checkpoint_with_elevator_items_restores_and_is_rewritten(make_world, tmp_path):
    path = tmp_path / "items.json"
    world = make_world(state_file=path)
    store = world.server.world_store
    checkpoint = store.capture("Before", "owner")
    directory = store.root / checkpoint["id"]
    manifest = json.loads((directory / "manifest.json").read_text("utf-8"))
    items_file = directory / store.datasets["items"].filename
    items = json.loads(items_file.read_text("utf-8")) + [legacy_record()]
    items_file.write_text(json.dumps(items), encoding="utf-8")
    (directory / "elevators.json").unlink()
    data = {
        name: json.loads((directory / store.datasets[name].filename).read_text("utf-8"))
        for name in manifest["checksums"]
        if name != "elevators"
    }
    manifest["checksums"], manifest["counts"] = _checksums(data), _counts(data)
    (directory / "manifest.json").write_text(json.dumps(manifest), encoding="utf-8")

    preview = store.preview(checkpoint["id"])
    store.restore(checkpoint["id"], preview["worldRevision"], "owner")
    assert "elevator-1" in world.server.elevator_service.elevators
    assert "elevator-1" not in world.server.items

    restarted = make_world(state_file=path).server.world_store
    rewritten = json.loads((directory / "manifest.json").read_text("utf-8"))
    assert "elevators" in rewritten["checksums"]
    assert json.loads((directory / "elevators.json").read_text("utf-8"))[0]["id"] == (
        "elevator-1"
    )
    assert (Path(restarted.root) / ".pre-migration" / checkpoint["id"]).is_dir()


def test_stop_chooser_matches_the_shared_web_app_fixture(world):
    runtime = runtime_of(world)
    stops = [
        ElevatorStop(id=name, x=10, y=10, z=z)
        for name, z in (("ground", 0), ("studio", 20), ("forty", 40), ("sixty", 60))
    ]
    car = Elevator(id="car", stops=stops, landingStopId="studio")
    world.server.elevator_service.elevators[car.id] = car
    runtime.callbacks = replace(
        runtime.callbacks,
        floor_name=lambda x, y, z: {0: "Ground", 20: "Studio"}.get(
            z, f"open air at z {z}"
        ),
    )
    fixture = json.loads(
        (
            Path(__file__).parents[2] / "client/src/elevators/destinations.fixture.json"
        ).read_text()
    )
    assert runtime.destination_controls(car) == fixture["parked"]
    live = runtime.live(car.id)
    live.state, live.targetStopId = "moving", "forty"
    assert runtime.destination_controls(car) == fixture["moving"]
    live.state, live.targetStopId = "door_open", None
    car = world.server.elevator_service.elevators[car.id] = car.model_copy(
        update={"landingStopId": "forty"}
    )
    assert runtime.destination_controls(car) == fixture["arrived"]
    two = car.model_copy(update={"stops": stops[::2], "landingStopId": "ground"})
    assert not runtime.destination_controls(two)["autoOpen"]


# ----- routes beyond one shaft ------------------------------------------------


def route(world, *places, landing: int = 0, **settings) -> Elevator:
    """Add an elevator whose stops are these (x, y, z) places, in order."""
    stops = [
        {"id": f"s{index}", "x": x, "y": y, "z": z}
        for index, (x, y, z) in enumerate(places)
    ]
    return world.server.elevator_service.add(
        {"stops": stops, "landingStopId": f"s{landing}", **settings}
    )


async def test_a_car_follows_its_route_through_stops_it_passes(world, instant):
    # Along a floor, then up: two legs of 4 and 3 at speed 1.
    car = route(world, (0, 0, 0), (4, 0, 0), (4, 0, 3), speed=1)
    rider = world.join("Rider", x=0, y=0, z=0)
    set_elevator_membership(rider, car.id)
    runtime = runtime_of(world)
    await runtime._travel(car, car.stops[0], car.stops[2])
    assert sum(instant) == pytest.approx(7)
    places = [
        (p.x, p.y, p.z)
        for p in world.transport.packets_of_type(rider, ElevatorPositionPacket)
    ]
    # Every square on the way in order, the middle stop passed without stopping.
    assert places == [(1, 0, 0), (2, 0, 0), (3, 0, 0), (4, 0, 0), (4, 0, 1), (4, 0, 2)]
    assert (rider.x, rider.y, rider.z) == (4, 0, 2)
    assert runtime.car_position(car) == (4, 0, 2)

    # Back the other way, a diagonal leg takes its straight-line length.
    instant.clear()
    world.transport.clear()
    diagonal = route(world, (20, 20, 0), (23, 24, 0), speed=1)
    await runtime._travel(diagonal, diagonal.stops[1], diagonal.stops[0])
    assert sum(instant) == pytest.approx(5)
    trip = [
        (p.x, p.y)
        for p in world.transport.packets_of_type(rider, ElevatorPositionPacket)
        if p.elevatorId == diagonal.id
    ]
    assert trip[0] == (22, 23) and trip[-1] == (21, 21)


async def test_a_shuttle_carries_riders_and_items_across_a_floor(world, instant):
    car = route(world, (10, 10, 0), (16, 10, 0), name="Shuttle")
    rider = world.join("Rider", x=10, y=10, z=0)
    observer = world.join("Observer", x=17, y=10, z=0)
    set_elevator_membership(rider, car.id)
    item = world.server.item_service.default_item(rider, "widget")
    item.carrierId = rider.id
    world.server.item_service.add_item(item)
    live = runtime_of(world).live(car.id)
    live.state, live.targetStopId = "moving", "s1"

    await runtime_of(world).run_cycle(car.id)

    assert current(world, car).landingStopId == "s1"
    assert (rider.x, rider.y, rider.z) == (16, 10, 0) and (item.x, item.y) == (16, 10)
    assert runtime_of(world).car_position(current(world, car)) == (16, 10, 0)
    sounds = world.transport.packets_of_type(observer, WorldSoundPacket)
    assert sounds and all((s.x, s.y, s.z) == (16, 10, 0) for s in sounds)


async def edit_stops(
    world, client, elevator, page: str = "chain", action: str = "", value=None
) -> EffectEditorResultPacket:
    """Send one stop editor request against the elevator's current revision."""
    from app.builder_authoring import revision

    live = world.server.elevator_service.elevators[elevator.id]
    await world.server._handle_message(
        client,
        json.dumps(
            {
                "type": "effect_editor",
                "requestId": "s",
                "target": "elevator_stops",
                "targetId": elevator.id,
                "page": page,
                "action": action,
                "revision": revision(live),
                **({} if value is None else {"value": value}),
            }
        ),
    )
    return last_editor_result(world, client)


def last_editor_result(world, client) -> EffectEditorResultPacket:
    """The editor's latest reply, which the grid sends as plain JSON."""
    reply = [
        p
        for p in world.transport.packets_to(client)
        if isinstance(p, dict) and p.get("type") == "effect_editor_result"
    ][-1]
    return EffectEditorResultPacket.model_validate(reply)


async def test_the_stop_editor_builds_a_route_in_order(world):
    builder = world.join("Builder", x=10, y=10, z=0)
    car = make_elevator(world.server)  # 10, 10 at 0 and 40, parked at 0
    kept = car.landingStopId
    listed = await edit_stops(world, builder, car)
    labels = [r["label"] for r in listed.rows]
    assert labels[0] == "1. Ground floor, 10, 10, 0"
    assert labels[1].startswith("2. ") and labels[1].endswith(", 10, 10, 40")
    assert labels[2] == "Add stop"
    # Walk across the floor and add the square: the route turns east.
    builder.x = 16
    added = await edit_stops(world, builder, car, action="add")
    assert added.ok and added.rows[2]["label"].endswith(", 16, 10, 0")
    # A second stop on the same square is work in progress, listed in World issues.
    again = await edit_stops(world, builder, car, action="add")
    assert again.ok and len(current(world, car).stops) == 4
    assert (
        "Elevator Elevator has more than one stop at 16, 10, 0. Move or remove one."
        in _world_issues(world.server)
    )
    removed = await edit_stops(world, builder, car, page="3", action="remove")
    assert removed.ok and len(current(world, car).stops) == 3

    # Move it earlier, nudge its Y and type its Z.
    opened = await edit_stops(world, builder, car, action="open:2")
    assert opened.title == "Stop 3"
    assert [r["id"] for r in opened.rows] == [
        "name",
        "x",
        "y",
        "z",
        "bypass",
        "up",
        "remove",
    ]
    moved = await edit_stops(world, builder, car, page="2", action="up")
    assert moved.page == "1"
    # From the list, a move stays on the list with the moved stop selected.
    listed = await edit_stops(world, builder, car)
    up = next(a for a in listed.rows[1]["contextActions"] if a["id"] == "up")
    there = await edit_stops(world, builder, car, page=up["page"], action=up["action"])
    assert (there.page, there.selectedId, there.title) == ("chain", "open:0", "Stops")
    down = next(a for a in there.rows[0]["contextActions"] if a["id"] == "down")
    back = await edit_stops(
        world, builder, car, page=down["page"], action=down["action"]
    )
    assert (back.page, back.selectedId) == ("chain", "open:1")
    await edit_stops(world, builder, car, page="1", action="y:next")
    typed = await edit_stops(world, builder, car, page="1", action="z:set", value=5)
    assert [r["label"] for r in typed.rows][1:4] == ["X, 16", "Y, 11", "Z, 5"]
    car = current(world, car)
    assert [(s.x, s.y, s.z) for s in car.stops] == [
        (10, 10, 0),
        (16, 11, 5),
        (10, 10, 40),
    ]
    assert car.landingStopId == kept

    # Bypass makes it a waypoint: still on the route, never offered.
    bypassed = await edit_stops(world, builder, car, page="1", action="bypass")
    assert bypassed.rows[4]["label"] == "Serve"
    car = current(world, car)
    assert car.stops[1].bypass and len(car.served) == 2
    options = runtime_of(world).destination_controls(car)["options"]
    assert [o["id"] for o in options] == [OPEN_DOOR, car.stops[2].id]
    assert world.server.elevator_service.at(16, 11, 5) is None
    # Work in progress may serve fewer than two stops; World issues says so.
    await edit_stops(world, builder, car, page="2", action="bypass")
    issues = world.server.elevator_service.issues()
    assert (
        "Elevator Elevator serves only one stop, so it can't take anyone anywhere."
        in (" ".join(issues))
    )
    await edit_stops(world, builder, car, page="2", action="bypass")
    await edit_stops(world, builder, car, page="1", action="bypass")

    # Removing the landing parks the car at the nearest stop left.
    removed = await edit_stops(world, builder, car, page="0", action="remove")
    assert removed.ok and removed.page == "chain"
    car = current(world, car)
    assert [(s.x, s.y, s.z) for s in car.stops] == [(16, 11, 5), (10, 10, 40)]
    assert car.landingStopId == car.stops[0].id
    await edit_stops(world, builder, car, page="1", action="remove")
    assert len(current(world, car).stops) == 1
    # The last stop stays; the refusal keeps the editor on that stop.
    last = await edit_stops(world, builder, car, action="open:0")
    last = await edit_stops(world, builder, car, page="0", action="remove")
    assert last.ok and last.page == "0"
    assert last.message == (
        "An elevator keeps at least one stop. Delete the elevator instead."
    )
    assert len(current(world, car).stops) == 1


async def test_the_stop_editor_refuses_stale_and_unauthorized_edits(world):
    builder = world.join("Builder", x=10, y=10, z=20)
    visitor = world.join("Visitor", x=10, y=10, z=20, permissions={"item.use"})
    car = make_elevator(world.server)
    denied = await edit_stops(world, visitor, car, action="add")
    assert not denied.ok and denied.message == "This elevator is no longer editable."
    await world.server._handle_message(
        builder,
        json.dumps(
            {
                "type": "effect_editor",
                "requestId": "s",
                "target": "elevator_stops",
                "targetId": car.id,
                "action": "add",
                "revision": "old",
            }
        ),
    )
    stale = last_editor_result(world, builder)
    assert stale.message == "Stops changed. Review and retry."
    assert len(current(world, car).stops) == 2


def test_a_route_names_stops_by_place_and_directions_by_order(world):
    car = route(world, (0, 0, 0), (6, 0, 0), (6, 0, 20), landing=1)
    controls = runtime_of(world).destination_controls(car)
    labels = [option["label"] for option in controls["options"]][1:]
    assert labels[0].endswith(", 0, 0, 0, back")
    assert labels[1].endswith(", 6, 0, 20, forward")
    assert controls["title"].endswith(", 6, 0, 0")


async def test_a_one_stop_car_in_progress_opens_and_lets_riders_out(world, no_cycle):
    car = route(world, (10, 10, 0))
    rider = world.join("Rider", x=10, y=10, z=0)
    live = runtime_of(world).live(car.id)
    await use(world, rider, car)
    live.state, live.doorOpen = "door_open", True
    await use(world, rider, car)
    assert rider.elevator_id == car.id and live.requestedStopIds == []
    assert runtime_of(world).destination_controls(car)["options"] == []
    await use(world, rider, car)
    assert rider.elevator_id is None


async def test_requests_at_a_waypoint_are_refused_like_the_offer(world, no_cycle):
    car = route(world, (10, 10, 0), (14, 10, 0), (18, 10, 0))
    car = world.server.elevator_service.update(
        car.id,
        {"stops": [{**s.model_dump(), "bypass": s.id == "s1"} for s in car.stops]},
    )
    live = runtime_of(world).live(car.id)
    walker = world.join("Walker", x=14, y=10, z=0)
    assert runtime_of(world).available_actions(walker) == []
    for secondary in (False, True):
        world.transport.clear()
        await use(world, walker, car, secondary=secondary)
        assert last_result(world, walker).message == "That elevator is not here."
    assert (live.state, live.requestedStopIds, live.doorOpen) == ("idle", [], False)

    # Aboard, a forged choice of the waypoint is refused too.
    rider = world.join("Rider", x=10, y=10, z=0)
    set_elevator_membership(rider, car.id)
    await world.server._handle_message(
        rider,
        json.dumps(
            {"type": "elevator_select_stop", "elevatorId": car.id, "stopId": "s1"}
        ),
    )
    assert last_result(world, rider).message == "That elevator stop is unavailable."
    assert live.requestedStopIds == []

    # A request queued before its stop was bypassed is skipped on departure.
    live.requestedStopIds = ["s1", "s2"]
    assert runtime_of(world)._next(car, consume=True).id == "s2"


async def test_a_car_parked_on_a_waypoint_still_answers_a_call(world, instant):
    car = route(world, (10, 10, 0), (14, 10, 0), landing=1)
    car = world.server.elevator_service.update(
        car.id,
        {"stops": [{**s.model_dump(), "bypass": s.id == "s1"} for s in car.stops]},
    )
    caller = world.join("Caller", x=10, y=10, z=0)
    monkey = runtime_of(world)
    await monkey.handle_use(caller, car.id, False)
    assert last_result(world, caller).message == "You call Elevator."
    await asyncio.gather(*monkey._tasks.values(), return_exceptions=True)
    assert current(world, car).landingStopId == "s0"


async def name_stop(world, builder, car, page: str, text: str):
    from app.builder_authoring import revision

    await world.server._handle_message(
        builder,
        json.dumps(
            {
                "type": "effect_editor",
                "requestId": "n",
                "target": "elevator_stops",
                "targetId": car.id,
                "page": page,
                "action": "name:set",
                "text": text,
                "revision": revision(current(world, car)),
            }
        ),
    )
    return last_editor_result(world, builder)


async def test_named_stops_are_announced_and_kept(make_world, tmp_path, no_cycle):
    world = make_world(state_file=tmp_path / "items.json")
    builder = world.join("Builder", x=0, y=0, z=0)
    # Two stops on one floor, and one above.
    car = route(world, (10, 10, 0), (14, 10, 0), (14, 10, 40))
    named = await name_stop(world, builder, car, "0", "  West Entrance ")
    assert named.ok and named.rows[0]["label"] == "Name, West Entrance"
    await name_stop(world, builder, car, "1", "Food Court")
    car = current(world, car)
    assert [s.name for s in car.stops] == ["West Entrance", "Food Court", ""]
    listed = await edit_stops(world, builder, car)
    assert listed.rows[0]["label"] == "1. West Entrance, 10, 10, 0"
    assert listed.rows[1]["label"] == "2. Food Court, 14, 10, 0"
    runtime = runtime_of(world)
    labels = [o["label"] for o in runtime.destination_controls(car)["options"]][1:]
    assert labels[0] == "Food Court, 14, 10, 0, forward"
    assert not labels[1].startswith("Food Court")  # unnamed: the floor's name
    assert runtime.status(car) == "Elevator is at West Entrance, door closed."

    # Arrival announces the name; renaming is allowed while a rider is aboard.
    rider = world.join("Rider", x=10, y=10, z=0)
    set_elevator_membership(rider, car.id)
    renamed = await name_stop(world, builder, car, "1", "Market")
    assert renamed.ok and not renamed.message
    moved = await edit_stops(world, builder, car, page="1", action="z:next")
    assert moved.message.startswith("Stops can only be changed")
    car = current(world, car)
    car = world.server.elevator_service.elevators[car.id] = car.model_copy(
        update={"landingStopId": "s1"}
    )
    await runtime._announce_arrival(car)
    arrival = world.transport.last_packet_of_type(rider, ElevatorStatusPacket)
    assert arrival.message == "Elevator arrives at Market. The door opens."
    set_elevator_membership(rider, None)

    # Names follow their stops through reorder, clearing and a restart.
    await edit_stops(world, builder, car, page="1", action="up")
    # Stops are the route: there is no whole-route X or Y to shift any more.
    from app.elevator_authoring import set_field
    from app.elevator_service import ElevatorError

    with pytest.raises(ElevatorError, match="Unknown elevator property"):
        set_field(current(world, car), "x", 20)
    await name_stop(world, builder, car, "2", "")
    car = current(world, car)
    assert [(s.name, s.x) for s in car.stops] == [
        ("Market", 14),
        ("West Entrance", 10),
        ("", 14),
    ]
    world.server.elevator_service.save_state()
    loaded = make_world(state_file=tmp_path / "items.json").server.elevator_service
    assert [s.name for s in loaded.elevators[car.id].stops] == [
        "Market",
        "West Entrance",
        "",
    ]


async def test_enter_in_a_shut_multistop_car_reopens_the_floor_list(world, no_cycle):
    rider = world.join("Rider", x=10, y=10, z=0)
    car = make_elevator(world.server, heights=(0, 40, 80))
    set_elevator_membership(rider, car.id)
    runtime = runtime_of(world)
    live = runtime.live(car.id)
    assert not live.doorOpen and live.state == "idle"
    # The list starts with a way out, while the door is shut.
    controls = runtime.destination_controls(car)
    assert controls["options"][0]["label"] == "Open door"
    await use(world, rider, car)
    status = world.transport.last_packet_of_type(rider, ElevatorStatusPacket)
    assert status.event == "choose" and not live.doorOpen
    await world.server._handle_message(
        rider,
        json.dumps(
            {
                "type": "elevator_select_stop",
                "elevatorId": car.id,
                "stopId": controls["options"][0]["id"],
            }
        ),
    )
    assert last_result(world, rider).message == "The Elevator door is opening."
    assert rider.elevator_id == car.id
    # A two-stop car still opens its door on Enter.
    pair = make_elevator(world.server, x=20, heights=(0, 40))
    other = world.join("Other", x=20, y=10, z=0)
    set_elevator_membership(other, pair.id)
    await use(world, other, pair)
    assert last_result(world, other).message == "The Elevator door is opening."
    # With the door already open, the list offers only floors.
    live.state, live.doorOpen = "idle", True
    assert "Open door" not in [
        o["label"] for o in runtime.destination_controls(car)["options"]
    ]


async def test_a_new_elevator_stop_takes_the_smallest_region_name(world):
    regions = world.server.region_service
    for region in (
        NamedRegion(
            id="hall",
            name="Hall",
            startZ=20,
            endZ=20,
            startX=0,
            startY=0,
            endX=30,
            endY=30,
        ),
        NamedRegion(
            id="desk",
            name="Front desk",
            startZ=20,
            endZ=20,
            startX=4,
            startY=4,
            endX=6,
            endY=6,
        ),
        NamedRegion(
            id="below",
            name="Basement",
            startZ=0,
            endZ=0,
            startX=0,
            startY=0,
            endX=9,
            endY=9,
        ),
    ):
        regions.regions[region.id] = region
    regions.restore_state(regions.dump_state())
    builder = world.join("Builder", x=5, y=5, z=20)
    draft = await author(world, builder, action="new")
    created = await author(world, builder, action="create", draft=draft.draft)
    elevator = world.server.elevator_service.elevators[created.elevatorId]
    assert [(s.x, s.y, s.z, s.name) for s in elevator.stops] == [
        (5, 5, 20, "Front desk")
    ]
    assert elevator.landingStopId == elevator.stops[0].id


async def test_two_stops_on_one_square_stop_service_until_the_builder_fixes_it(
    world, no_cycle
):
    from app.protocol_models.spaces import ElevatorStop

    rider = world.join("Rider", x=10, y=10, z=0)
    caller = world.join("Caller", x=10, y=10, z=40)
    elevator = make_elevator(world.server)
    live = runtime_of(world).live(elevator.id)
    # Work in progress: a second served stop on the 40 square.
    current(world, elevator).stops.append(ElevatorStop(id="dup", x=10, y=10, z=40))
    refused = "Elevator is unfinished: it has more than one stop at 10, 10, 40."
    for person in (rider, caller):
        await use(world, person, elevator)
        assert (last_result(world, person).ok, last_result(world, person).message) == (
            False,
            refused,
        )
    assert rider.elevator_id is None and live.state == "idle"
    assert live.requestedStopIds == []
    # Status still reads, and a rider already aboard cannot choose a floor.
    await use(world, rider, elevator, secondary=True)
    assert last_result(world, rider).ok
    set_elevator_membership(rider, elevator.id)
    await choose(world, rider, elevator, 40)
    assert last_result(world, rider).message == refused
    assert live.requestedStopIds == [] and live.state == "idle"
    set_elevator_membership(rider, None)
    # Removing the duplicate puts the car back in service.
    current(world, elevator).stops.pop()
    await use(world, rider, elevator)
    assert last_result(world, rider).message == "The Elevator door is opening."
