"""Platform exit navigation uses the same live support and walls as walking."""

import json
from pathlib import Path

from app.models import BroadcastPositionPacket, Platform
from app.platform_exits import reachable_platform_exits
from app.world_readouts import project_arrival


def platform(key, name, x1, y1, x2, y2, z=0):
    return Platform(id=key, name=name, startX=x1, startY=y1, endX=x2, endY=y2, z=z)


def discover(world, actor):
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


async def move(world, actor, dx, dy=0):
    await world.server._handle_message(
        actor, json.dumps(dict(type="move", dx=dx, dy=dy))
    )


def test_adjacent_platform_exit_names_direction_once_along_its_boundary(world):
    world.server.platform_service.platforms = {
        "hall": platform("hall", "Hall", 0, 0, 2, 4),
        "gallery": platform("gallery", "Gallery", 3, 1, 5, 3),
    }
    actor = world.join("Walker", x=1, y=1)
    assert discover(world, actor) is None
    actor.x = 2
    arrival = discover(world, actor)
    assert arrival is not None
    fixture = json.loads(
        (
            Path(__file__).parents[2] / "client/src/state/fixtures/worldReadouts.json"
        ).read_text()
    )
    assert arrival.model_dump(exclude_none=True) == fixture["platformExit"]
    assert [(e.label, e.navigation.dx, e.navigation.dy) for e in arrival.entries] == [
        ("Gallery, exit east", 1, 0)
    ]
    actor.y = 2
    assert discover(world, actor) is None
    actor.x = 1
    assert discover(world, actor) is None
    actor.x = 2
    assert [e.label for e in discover(world, actor).entries] == ["Gallery, exit east"]


async def test_wall_blocks_exit_offer_and_actual_crossing(make_world):
    world = make_world(
        structure_presets={"solid": {"title": "Wall", "movementBlocked": True}}
    )
    world.server.platform_service.platforms = {
        "hall": platform("hall", "Hall", 0, 0, 2, 4),
        "gallery": platform("gallery", "Gallery", 3, 0, 5, 4),
    }
    actor = world.join("Walker", x=2, y=2)
    wall = world.server.structure_service.add_wall(
        actor, preset_id="solid", direction="east"
    )
    world.server.structure_service.set_wall_endpoint(
        wall.id, endpoint="start", coordinate=0
    )
    world.server.structure_service.set_wall_endpoint(
        wall.id, endpoint="end", coordinate=4
    )
    assert reachable_platform_exits(world.server, actor) == []
    await move(world, actor, 1)
    assert actor.x == 2
    world.server.structure_service.remove(wall.id)
    assert [e.label for e in reachable_platform_exits(world.server, actor)] == [
        "Gallery, exit east"
    ]
    actor.next_movement_at_ms = 0
    actor.last_movement_at_ms = None
    await move(world, actor, 1)
    assert actor.x == 3


async def test_ladder_can_leave_and_reenter_an_intermediate_platform(world):
    server = world.server
    server.platform_service.platforms["gallery"] = platform(
        "gallery", "Gallery", 6, 5, 8, 5, 2
    )
    ladder = server.incline_service.add(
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
    actor = world.join(
        "Climber", x=5, y=5, z=2, incline_id=ladder.id, incline_progress=2
    )
    assert [e.label for e in reachable_platform_exits(server, actor)] == [
        "Gallery, exit east"
    ]
    await move(world, actor, 1)
    assert (actor.x, actor.z, actor.incline_id) == (6, 2, None)
    assert (
        server.platform_service.platform_at(actor.x, actor.y, actor.z).name == "Gallery"
    )
    actor.next_movement_at_ms = 0
    actor.last_movement_at_ms = None
    await move(world, actor, -1)
    assert (actor.x, actor.z, actor.incline_id, actor.incline_progress) == (
        5,
        2,
        ladder.id,
        2,
    )


def test_fractional_step_does_not_offer_floor_at_rounded_coordinates(world):
    server = world.server
    server.platform_service.platforms["gallery"] = platform(
        "gallery", "Gallery", 6, 5, 8, 5, 1
    )
    ramp = server.incline_service.add(
        dict(
            name="Ramp",
            startX=5,
            startY=5,
            startZ=0,
            direction="east",
            length=4,
            stepLengthTenths=5,
            heightChangeTenths=10,
        )
    )
    actor = world.join("Climber", x=5, y=5, z=1, incline_id=ramp.id, incline_progress=1)
    assert reachable_platform_exits(server, actor) == []
