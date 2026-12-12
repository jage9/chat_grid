"""Nearest-first ordering shared by World Builder lists and landmark readouts."""

import json

from app.landmarks import nearest_point, ordered
from app.protocol_models.spaces import (
    Elevator,
    ElevatorStop,
    Incline,
    NamedRegion,
    Platform,
    WallStructure,
)
from .conftest import make_elevator


def region(identity: str, name: str, x0: int, y0: int, x1: int, y1: int, z: int = 0):
    return NamedRegion(
        id=identity, name=name, startZ=z, endZ=z, startX=x0, startY=y0, endX=x1, endY=y1
    )


def test_distance_is_to_the_nearest_point_of_the_geometry():
    long_hall = region("hall", "Hall", 0, 0, 100, 2)
    assert nearest_point(long_hall, 50, 10, 0) == (50, 2, 0)
    assert nearest_point(long_hall, 1, 1, 0) == (1, 1, 0)
    wall = WallStructure(
        id="w",
        title="Wall",
        startZ=40,
        endZ=40,
        startX=5,
        startY=5,
        orientation="vertical",
        length=10,
    )
    assert nearest_point(wall, 0, 12, 0) == (5, 12, 40)
    assert nearest_point(wall, 0, 99, 0) == (5, 14, 40)
    # An elevator is as near as its nearest served stop, not its first stop or car.
    car = Elevator(
        id="car",
        name="Car",
        stops=[
            ElevatorStop(id="a", x=0, y=0, z=0),
            ElevatorStop(id="b", x=0, y=0, z=80, bypass=True),
            ElevatorStop(id="c", x=0, y=0, z=120),
        ],
        landingStopId="a",
    )
    assert nearest_point(car, 0, 0, 90) == (0, 0, 120)
    ramp = Incline(
        id="r",
        name="Ramp",
        startX=0,
        startY=0,
        startZ=0,
        direction="north",
        length=10,
        heightChangeTenths=40,
    )
    # The incline's own step nearest a point beside its upper end.
    x, y, z = nearest_point(ramp, 3, 10, 40)
    assert (x, y, z) == (0, 10, 40)


def test_order_is_nearest_first_with_stable_ties_and_depends_on_where_you_stand():
    near = region("near", "Zeta", 4, 4, 6, 6)
    far = region("far", "Alpha", 40, 40, 42, 42)
    above = region("above", "Upstairs", 4, 4, 6, 6, z=40)
    twin_b = region("b", "Beta", 10, 0, 10, 0)
    twin_a = region("a", "alpha", 0, 10, 0, 10)
    deck = Platform(id="deck", name="Deck", startX=0, startY=0, endX=1, endY=1, z=0)
    rows = ordered(
        [("region", e) for e in (far, above, twin_b, near, twin_a)]
        + [("platform", deck)],
        0,
        0,
        0,
    )
    assert [entity.id for _, entity, _ in rows] == [
        "deck",
        "near",
        "a",
        "b",
        "above",
        "far",
    ]
    # Standing elsewhere reorders the same entities.
    rows = ordered([("region", far), ("region", near)], 41, 41, 0)
    assert [entity.id for _, entity, _ in rows] == ["far", "near"]


async def test_the_landmark_readout_lists_every_kind_nearest_first(world):
    from app.protocol_models.player import WorldReadoutResultPacket

    regions = world.server.region_service
    regions.regions["desk"] = region("desk", "Front desk", 2, 2, 3, 3)
    regions.restore_state(regions.dump_state())
    walker = world.join("Walker", x=2, y=2, z=0)
    car = make_elevator(world.server)
    await world.server._handle_message(
        walker,
        json.dumps({"type": "world_readout", "requestId": "r", "kind": "landmarks"}),
    )
    result = world.transport.last_packet_of_type(walker, WorldReadoutResultPacket)
    rows = {row.id: row for row in result.entries}
    # Standing inside the region reads it as here, first.
    assert result.entries[0].id == "desk"
    assert rows["desk"].landmark == "region"
    assert rows["desk"].description.startswith("Front desk, named region, here")
    assert rows[car.id].landmark == "elevator"
    distances = [
        (row.x - 2) ** 2 + (row.y - 2) ** 2 + row.z**2 for row in result.entries
    ]
    assert distances == sorted(distances)


async def test_locate_skips_containing_platforms_but_preserves_the_complete_list(world):
    from app.protocol_models.player import WorldReadoutResultPacket

    platforms = world.server.platform_service.platforms
    platforms.clear()
    platforms["ground"] = Platform(
        id="ground",
        name="Ground",
        startX=-100,
        startY=-100,
        endX=100,
        endY=100,
        z=0,
    )
    platforms["upper"] = platforms["ground"].model_copy(
        update={"id": "upper", "name": "Upper", "z": 40}
    )
    actor = world.join("Walker", x=0, y=0, z=0)

    async def snapshot():
        await world.server._handle_message(
            actor,
            json.dumps(
                {"type": "world_readout", "requestId": "r", "kind": "landmarks"}
            ),
        )
        return world.transport.last_packet_of_type(actor, WorldReadoutResultPacket)

    # The footprint on another floor remains eligible even directly overhead.
    result = await snapshot()
    assert [row.id for row in result.entries] == ["ground", "upper"]
    assert result.text == result.entries[1].description

    world.server.region_service.regions["desk"] = region("desk", "Desk", 2, 0, 3, 1)
    result = await snapshot()
    assert [row.id for row in result.entries] == ["ground", "desk", "upper"]
    assert result.text == result.entries[1].description

    world.server.region_service.regions.clear()
    platforms.pop("upper")
    result = await snapshot()
    assert [row.id for row in result.entries] == ["ground"]
    assert result.text == ""


async def test_landmarks_offer_server_owned_edit_actions_by_current_permission(world):
    from app.protocol_models.player import WorldReadoutResultPacket

    from app.protocol_models.spaces import WallDoor

    regions = world.server.region_service
    regions.regions["desk"] = region("desk", "Front desk", 2, 2, 3, 3)
    world.server.structure_service.structures["lobby"] = WallStructure(
        id="lobby",
        title="Lobby wall",
        startZ=0,
        endZ=0,
        startX=0,
        startY=8,
        orientation="horizontal",
        length=4,
        doors=[WallDoor(id="front", offset=1, z=0, title="Front door")],
    )

    async def rows(person):
        await world.server._handle_message(
            person,
            json.dumps(
                {"type": "world_readout", "requestId": "r", "kind": "landmarks"}
            ),
        )
        result = world.transport.last_packet_of_type(person, WorldReadoutResultPacket)
        return {row.id: row for row in result.entries}

    builder = world.join("Builder", permissions={"world.structure.edit"})
    visitor = world.join("Visitor", permissions=set())
    built = await rows(builder)
    assert [action.id for action in built["desk"].actions] == ["edit"]
    descriptor = built["desk"].actions[0]
    assert descriptor.executor.action.id == "builder.open"
    assert descriptor.executor.action.data == {"kind": "region", "parent": ""}
    # A door is edited through its wall, so wall access covers it.
    assert [action.id for action in built["front"].actions] == ["edit"]
    assert built["front"].actions[0].executor.action.data == {
        "kind": "door",
        "parent": "lobby",
    }
    # Platforms need a different permission.
    assert not any(r.actions for r in built.values() if r.landmark == "platform")
    assert not any(r.actions for r in (await rows(visitor)).values())


async def test_a_door_is_its_own_landmark_at_its_wall_edge_with_its_wall_as_parent(
    world,
):
    from app.protocol_models.player import WorldReadoutResultPacket
    from app.protocol_models.spaces import WallDoor

    structures = world.server.structure_service
    structures.structures["lobby"] = WallStructure(
        id="lobby",
        title="Lobby wall",
        startZ=0,
        endZ=0,
        startX=0,
        startY=8,
        orientation="horizontal",
        length=12,
        doors=[WallDoor(id="front", offset=10, z=0, title="Front door")],
    )
    walker = world.join("Walker", x=10, y=7, z=0)
    await world.server._handle_message(
        walker,
        json.dumps({"type": "world_readout", "requestId": "r", "kind": "landmarks"}),
    )
    result = world.transport.last_packet_of_type(walker, WorldReadoutResultPacket)
    rows = {row.id: row for row in result.entries}
    door = rows["front"]
    assert (door.landmark, door.parent, door.x, door.y) == ("door", "lobby", 10, 8)
    assert door.description.startswith("Front door, door in Lobby wall, ")
    assert rows["lobby"].parent == ""
