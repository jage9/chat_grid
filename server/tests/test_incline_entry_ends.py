"""Enforce incline entrance choices through player movement and live projections."""

import asyncio
import json

import pytest

from app.models import BroadcastPositionPacket, ClimbRefusedPacket, Platform
from app.platform_exits import reachable_incline_entries
from app.world_readouts import project_arrival


@pytest.fixture
def climb_world(world, monkeypatch):
    """Provide two supported landings and one movement window per player intent."""
    server = world.server
    server.platform_service.platforms["upper"] = Platform(
        id="upper", name="Upper landing", startX=4, startY=4, endX=6, endY=6, z=4
    )
    now = [10_000]
    monkeypatch.setattr(server.item_service, "now_ms", lambda: now[0])

    async def instant(_seconds):
        return None

    monkeypatch.setattr(server.movement, "sleep", instant)

    async def send(actor, **packet):
        now[0] += 1000
        world.transport.clear()
        await server._handle_message(actor, json.dumps(packet))
        if actor.climb_task is not None:
            await actor.climb_task

    return world, send


def add_ladder(world, entry_ends, *, descending=False):
    return world.server.incline_service.add(
        dict(
            name="Fire pole" if descending else "Ladder",
            startX=5,
            startY=5,
            startZ=4 if descending else 0,
            direction="east",
            length=4,
            stepLengthTenths=0,
            heightChangeTenths=-10 if descending else 10,
            entryEnds=entry_ends,
        )
    )


def navigation(world, actor):
    return project_arrival(
        world.server,
        actor,
        BroadcastPositionPacket(
            type="update_position",
            id=actor.id,
            x=actor.x,
            y=actor.y,
            z=actor.z,
            facingDeg=actor.facing_deg,
            acousticZoneId=f"floor:{actor.z}",
        ),
    )


@pytest.mark.parametrize("descending", [False, True])
@pytest.mark.parametrize("entry_ends", ["both", "start", "end", "none"])
async def test_only_enabled_authored_ends_offer_and_accept_boarding(
    climb_world, entry_ends, descending
):
    world, send = climb_world
    add_ladder(world, entry_ends, descending=descending)
    for at_start in (True, False):
        height = 4 if descending == at_start else 0
        actor = world.join(f"Climber {at_start}", x=5, y=5, z=height)
        enabled = entry_ends == "both" or entry_ends == ("start" if at_start else "end")
        navigation(world, actor)
        actor.x = 4
        navigation(world, actor)
        actor.x = 5
        announced = navigation(world, actor)
        matching = [
            entry
            for entry in (announced.entries if announced is not None else [])
            if entry.label.startswith(("Ladder,", "Fire pole,"))
        ]
        assert len(matching) == 1
        if enabled:
            assert "closed" not in matching[0].label
            assert matching[0].navigation is not None
        else:
            assert "closed" in matching[0].label
            assert matching[0].navigation is not None
        await send(actor, type="climb", direction="down" if height else "up")
        assert actor.z == (height + (-1 if height else 1) if enabled else height)
        assert (
            bool(world.transport.packets_of_type(actor, ClimbRefusedPacket)) != enabled
        )


async def test_fire_pole_descends_from_authored_start_and_refuses_reversal(climb_world):
    world, send = climb_world
    add_ladder(world, "start", descending=True)
    actor = world.join("Firefighter", x=5, y=5, z=4)
    await send(actor, type="climb", direction="down")
    assert actor.z == 3
    await send(actor, type="climb", direction="up")
    assert actor.z == 3
    assert world.transport.packets_of_type(actor, ClimbRefusedPacket)
    for expected in (2, 1, 0):
        await send(actor, type="climb", direction="down")
        assert actor.z == expected
    assert actor.incline_id is None
    await send(actor, type="climb", direction="up")
    assert actor.z == 0


async def test_closed_incline_end_is_actionable_but_missing_direction_is_silent(
    climb_world,
):
    world, send = climb_world
    add_ladder(world, "start")
    actor = world.join("Climber", x=5, y=5, z=4)
    await send(actor, type="climb", direction="down")
    refusals = world.transport.packets_of_type(actor, ClimbRefusedPacket)
    assert [packet.message for packet in refusals] == [
        "Ladder is closed to entry from this end."
    ]

    world.transport.clear()
    await send(actor, type="climb", direction="up")
    assert world.transport.packets_of_type(actor, ClimbRefusedPacket) == []


async def test_disabling_entrances_keeps_a_riders_safe_way_out(climb_world):
    world, send = climb_world
    ladder = add_ladder(world, "both")
    actor = world.join("Climber", x=5, y=5)
    await send(actor, type="climb", direction="up")
    world.server.incline_service.update(ladder.id, {"entryEnds": "none"})
    await send(actor, type="climb", direction="up")
    await send(actor, type="climb", direction="down")
    assert actor.z == 1
    for expected in (2, 3, 4):
        await send(actor, type="climb", direction="up")
        assert actor.z == expected
    assert actor.incline_id is None
    await send(actor, type="climb", direction="down")
    assert actor.z == 4


@pytest.mark.parametrize("entry_ends", ["start", "end", "none"])
async def test_limited_ladder_cannot_be_entered_from_an_intermediate_platform(
    climb_world, entry_ends
):
    world, send = climb_world
    add_ladder(world, entry_ends)
    world.server.platform_service.platforms["middle"] = Platform(
        id="middle", name="Middle landing", startX=6, startY=5, endX=8, endY=5, z=2
    )
    actor = world.join("Climber", x=6, y=5, z=2)
    assert reachable_incline_entries(world.server, actor) == []
    await send(actor, type="move", dx=-1, dy=0)
    assert (actor.x, actor.y, actor.z, actor.incline_id) == (6, 5, 2, None)


async def test_closed_end_remains_visible_as_closed(climb_world):
    world, _send = climb_world
    add_ladder(world, "start")
    actor = world.join("Climber", x=5, y=5, z=4)
    navigation(world, actor)
    actor.x = 4
    navigation(world, actor)
    actor.x = 5
    announced = navigation(world, actor)
    assert announced is not None
    assert [entry.label for entry in announced.entries] == [
        "Ladder, down, face west, closed to entry"
    ]
    assert announced.entries[0].navigation.model_dump() == {
        "dx": -1,
        "dy": 0,
        "dz": -1,
    }


async def test_closed_side_entrance_remains_visible(climb_world):
    world, _send = climb_world
    world.server.incline_service.add(
        dict(
            name="West stairs",
            startX=5,
            startY=5,
            startZ=0,
            direction="east",
            length=4,
            stepLengthTenths=10,
            heightChangeTenths=10,
            entryEnds="start",
        )
    )
    world.server.platform_service.platforms["upper-approach"] = Platform(
        id="upper-approach",
        name="Upper approach",
        startX=10,
        startY=5,
        endX=11,
        endY=5,
        z=4,
    )
    actor = world.join("Climber", x=10, y=5, z=4)
    navigation(world, actor)
    actor.x = 11
    navigation(world, actor)
    actor.x = 10
    announced = navigation(world, actor)
    assert announced is not None
    entry = next(
        row for row in announced.entries if row.label.startswith("West stairs,")
    )
    assert entry.label == "West stairs, closed entrance west"
    assert entry.navigation.model_dump() == {"dx": -1, "dy": 0, "dz": 0}


async def test_disabling_entry_during_timed_departure_cancels_boarding(
    climb_world, monkeypatch
):
    world, _send = climb_world
    ladder = add_ladder(world, "both")
    actor = world.join("Climber", x=5, y=5)
    release = asyncio.Event()
    monkeypatch.setattr(world.server.movement, "sleep", lambda seconds: release.wait())
    await world.server._handle_message(
        actor, json.dumps(dict(type="climb", direction="up"))
    )
    pending = actor.climb_task
    assert pending is not None
    world.server.incline_service.update(ladder.id, {"entryEnds": "none"})
    release.set()
    await pending
    assert (actor.x, actor.y, actor.z, actor.incline_id) == (5, 5, 0, None)
