"""Arrival speech prioritizes items and omits the connection just crossed."""

import json
from pathlib import Path

from app.models import (
    BroadcastPositionPacket,
    Platform,
    TeleportTransitionPacket,
    WallDoor,
    LocationArrivalPacket,
)
from app.world_readouts import project_arrival, readout
from app.models import WorldReadoutPacket


def discover(world, actor):
    """Publish a position through the same projection used for accepted movement."""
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
            movement="walk",
        ),
    )


def labels(arrival):
    return [entry.label for entry in arrival.entries] if arrival else []


async def move(world, actor, dx, dy=0):
    """Use the authoritative movement handler and return its arrival projection."""
    actor.next_movement_at_ms = 0
    actor.last_movement_at_ms = None
    world.transport.clear()
    await world.server._handle_message(
        actor, json.dumps(dict(type="move", dx=dx, dy=dy))
    )
    arrivals = world.transport.packets_of_type(actor, LocationArrivalPacket)
    return arrivals[-1] if arrivals else None


def set_platforms(world):
    world.server.platform_service.platforms = {
        "hall": Platform(
            id="hall", name="Hall", startX=0, startY=0, endX=2, endY=4, z=0
        ),
        "gallery": Platform(
            id="gallery", name="Gallery", startX=3, startY=0, endX=3, endY=4, z=0
        ),
        "studio": Platform(
            id="studio", name="Studio", startX=4, startY=0, endX=6, endY=4, z=0
        ),
    }


def add_item(world, actor, x):
    item = world.server.item_service.default_item(actor, "widget")
    item.title = "Cabinet"
    item.x = item.endX = x
    item.y = item.endY = 2
    world.server.item_service.add_item(item)


def test_items_precede_new_platform_connections(world):
    set_platforms(world)
    actor = world.join("Walker", x=1, y=2)
    add_item(world, actor, 2)
    discover(world, actor)
    actor.x = 2
    arrival = discover(world, actor)
    fixture = json.loads(
        (
            Path(__file__).parents[2] / "client/src/state/fixtures/worldReadouts.json"
        ).read_text()
    )
    assert arrival is not None
    assert arrival.model_dump(exclude_none=True) == fixture["itemBeforeExit"]


async def test_crossed_exit_and_door_rearm_after_leaving_the_arrival_square(make_world):
    world = make_world(
        structure_presets={"solid": {"title": "Wall", "movementBlocked": True}}
    )
    set_platforms(world)
    actor = world.join("Walker", x=2, y=2)
    wall = world.server.structure_service.add_wall(
        actor, preset_id="solid", direction="east"
    )
    wall.doors.append(
        WallDoor(id="crossed", title="Gallery door", offset=0, z=0, isOpen=True)
    )
    actor.x = 3
    north = world.server.structure_service.add_wall(
        actor, preset_id="solid", direction="north"
    )
    north.doors.append(
        WallDoor(id="other", title="Side room", offset=0, z=0, isOpen=True)
    )
    add_item(world, actor, 3)
    actor.x = 2
    discover(world, actor)
    said = labels(await move(world, actor, 1))
    assert said == ["Cabinet", "Studio, east", "Door north (Side room)"]
    assert discover(world, actor) is None
    location = readout(
        world.server,
        actor,
        WorldReadoutPacket(type="world_readout", requestId="inspect", kind="location"),
    )
    assert "Gallery door, west" in location.text
    actor.y = 3
    assert "Hall, west" in labels(discover(world, actor))
    actor.y = 2
    assert "Door west (Gallery door)" in labels(discover(world, actor))


def test_side_exit_does_not_immediately_announce_return_to_the_ladder(world):
    ladder = world.server.incline_service.add(
        dict(
            name="Ladder",
            startX=5,
            startY=5,
            startZ=0,
            direction="east",
            length=4,
            stepLengthTenths=0,
            heightChangeTenths=10,
        )
    )
    world.server.platform_service.platforms["gallery"] = Platform(
        id="gallery", name="Gallery", startX=6, startY=5, endX=8, endY=5, z=2
    )
    actor = world.join(
        "Climber", x=5, y=5, z=2, incline_id=ladder.id, incline_progress=2
    )
    discover(world, actor)
    actor.x = 6
    actor.incline_id = actor.incline_progress = None
    assert not any("Ladder" in label for label in labels(discover(world, actor)))
    actor.x = 7
    discover(world, actor)
    actor.x = 6
    assert "Ladder, entrance west" in labels(discover(world, actor))
    actor.x = 5
    actor.incline_id, actor.incline_progress = ladder.id, 2
    assert not any("Gallery" in label for label in labels(discover(world, actor)))


async def test_diagonal_crossing_preserves_a_different_door_on_the_same_wall(
    make_world,
):
    world = make_world(
        structure_presets={"solid": {"title": "Wall", "movementBlocked": True}}
    )
    set_platforms(world)
    actor = world.join("Walker", x=2, y=2)
    wall = world.server.structure_service.add_wall(
        actor, preset_id="solid", direction="east"
    )
    wall = world.server.structure_service.set_wall_endpoint(
        wall.id, endpoint="end", coordinate=3
    )
    wall.doors.extend(
        [
            WallDoor(id="crossed", title="Crossed door", offset=0, z=0, isOpen=True),
            WallDoor(id="neighbor", title="Neighbor door", offset=1, z=0, isOpen=True),
        ]
    )
    discover(world, actor)
    assert "Door west (Neighbor door)" in labels(await move(world, actor, 1, 1))


def test_adjacent_teleport_keeps_the_return_exit_announcement(world):
    set_platforms(world)
    actor = world.join("Walker", x=2, y=2)
    discover(world, actor)
    actor.x = 3
    arrival = project_arrival(
        world.server,
        actor,
        TeleportTransitionPacket(
            type="teleport_transition",
            phase="complete",
            x=3,
            y=2,
            z=0,
            durationMs=100,
        ),
    )
    assert "Hall, west" in labels(arrival)


async def test_long_height_changing_climb_suppresses_its_crossed_landing_door(
    make_world, monkeypatch
):
    world = make_world(
        structure_presets={"solid": {"title": "Wall", "movementBlocked": True}}
    )
    server = world.server
    server.platform_service.platforms = {
        "lower": Platform(
            id="lower", name="Lower", startX=0, startY=0, endX=2, endY=4, z=0
        ),
        "upper": Platform(
            id="upper", name="Upper", startX=12, startY=0, endX=14, endY=4, z=4
        ),
    }
    actor = world.join("Climber", x=12, y=2, z=4)
    wall = server.structure_service.add_wall(actor, preset_id="solid", direction="west")
    wall.doors.append(
        WallDoor(id="upper-door", title="Upper door", offset=0, z=4, isOpen=True)
    )
    server.incline_service.add(
        dict(
            name="Long step",
            startX=2,
            startY=2,
            startZ=0,
            direction="east",
            length=1,
            stepLengthTenths=100,
            heightChangeTenths=40,
        )
    )
    actor.x, actor.z = 2, 0
    discover(world, actor)

    async def instant(_seconds):
        return None

    monkeypatch.setattr(server.movement, "sleep", instant)
    world.transport.clear()
    await server._handle_message(actor, json.dumps(dict(type="climb", direction="up")))
    assert actor.climb_task is not None
    await actor.climb_task
    assert (actor.x, actor.y, actor.z) == (12, 2, 4)
    said = [
        row.label
        for arrival in world.transport.packets_of_type(actor, LocationArrivalPacket)
        for row in arrival.entries
    ]
    assert "Upper" not in said
    assert "Door west (Upper door)" not in said
    inspected = readout(
        server,
        actor,
        WorldReadoutPacket(type="world_readout", requestId="inspect", kind="location"),
    )
    assert "Upper door, west" in inspected.text
    await move(world, actor, 0, 1)
    assert "Door west (Upper door)" in labels(await move(world, actor, 0, -1))
