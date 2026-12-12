"""Walls that span an authored vertical range: geometry, movement, sound and editing."""

import json

import pytest

import app.world_state as storage
from app.acoustics import AcousticEvaluator, AcousticPoint
from app.client import ClientConnection
from app.config import StructurePresetConfig
from app.door_actions import available_actions
from app.elevator_runtime import set_elevator_membership
from app.landmarks import DoorLandmark, nearest_point
from app.models import (
    BuilderAuthoringResultPacket,
    DoorActionResultPacket,
    WallDoor,
    WallStructure,
    WorldSoundPacket,
    WorldAcousticsPacket,
)
from app.platform_service import PlatformService
from app.sound_library import SoundResource
from app.structure_service import StructureError, StructureService

from .conftest import make_elevator
from .test_builder_authoring import request, edit
from .test_inclines import Grid, PRESETS, position
from .test_voice_acoustics import publish, latest
from .test_world_acoustics import initialize, emitter
from .test_world_checkpoints import create_store

SOLID = {"title": "Wall", "movementBlocked": True, "contactSound": "/sounds/wall.ogg"}


def structures(geometry: PlatformService | None = None) -> StructureService:
    return StructureService(
        state_file=None,
        grid_size=10,
        presets={"solid": SOLID},
        geometry=geometry or PlatformService(state_file=None, grid_size=10),
    )


def placer(x=4, y=4, z=0) -> ClientConnection:
    return ClientConnection(websocket=object(), id="builder", x=x, y=y, z=z)  # type: ignore[arg-type]


def blocking(service: StructureService, z: float):
    """The wall stopping a step east from (4, 4) to (5, 4) at elevation z."""
    return service.blocking_wall_for_move(x=4, y=4, z=z, next_x=5, next_y=4)


def tall_east_wall(service: StructureService, start=0, end=40) -> WallStructure:
    wall = service.add_wall(placer(z=start), preset_id="solid", direction="east")
    if end != start:
        wall = service.set_wall_elevation(wall.id, edge="end", z=end)
    return wall


# Geometry and validation


def test_new_walls_are_flat_at_the_builder_and_presets_never_change_geometry():
    service = structures()
    wall = service.add_wall(placer(z=40), preset_id="solid", direction="north")
    assert (wall.startZ, wall.endZ) == (40, 40)
    assert "height" not in wall.model_dump() and "floorZ" not in wall.model_dump()
    wall = service.set_wall_elevation(wall.id, edge="start", z=0)
    reset = service.update_wall(
        wall.id,
        preset_id="solid",
        sound_transmission=None,
        occlusion_lowpass_hz=None,
        contact_sound=None,
    )
    assert (reset.startZ, reset.endZ) == (0, 40)
    assert "height" not in service.preset_snapshot()[0]
    # A deployment's old preset height is accepted and ignored.
    assert "height" not in StructurePresetConfig(height=40).model_dump()


@pytest.mark.parametrize(
    "z, blocked",
    [(-1, False), (0, True), (20.5, True), (40, True), (40.5, False), (41, False)],
)
def test_crossings_block_only_within_the_inclusive_span(z, blocked):
    service = structures()
    wall = tall_east_wall(service)
    assert (blocking(service, z) == wall) is blocked
    crossed = service.walls_crossed_for_move(x=5, y=4, z=z, next_x=4, next_y=4)
    assert [entry.id for entry in crossed] == ([wall.id] if blocked else [])


def test_diagonal_corner_rule_uses_each_wall_span():
    service = structures()
    tall_east_wall(service)
    north = service.add_wall(placer(z=0), preset_id="solid", direction="north")
    assert service.blocking_wall_for_move(x=4, y=4, z=0, next_x=5, next_y=5)
    # At 40 only the east wall stands, so the route around the corner is open.
    assert service.blocking_wall_for_move(x=4, y=4, z=40, next_x=5, next_y=5) is None
    service.set_wall_elevation(north.id, edge="end", z=40)
    assert service.blocking_wall_for_move(x=4, y=4, z=40, next_x=5, next_y=5)


def test_stacked_walls_share_an_edge_only_on_disjoint_spans():
    service = structures()
    lower = tall_east_wall(service, 0, 39)
    upper = tall_east_wall(service, 40, 40)
    assert blocking(service, 39) == lower and blocking(service, 40) == upper
    with pytest.raises(StructureError, match="already occupies"):
        service.set_wall_elevation(lower.id, edge="end", z=40)
    with pytest.raises(StructureError, match="already occupies"):
        service.slide_wall_elevation(lower.id, z=1)
    with pytest.raises(StructureError, match="already occupies"):
        service.add_wall(placer(z=20), preset_id="solid", direction="east")
    assert service.structures[lower.id] == lower
    assert blocking(service, 39) == lower and blocking(service, 40) == upper
    # Sliding below leaves the index consistent for both walls.
    moved = service.slide_wall_elevation(lower.id, z=-50)
    assert (moved.startZ, moved.endZ) == (-50, -11)
    assert blocking(service, 0) is None and blocking(service, -11) == moved


def test_reversed_elevations_are_rejected_and_leave_the_wall_intact():
    service = structures()
    wall = tall_east_wall(service, 0, 10)
    with pytest.raises(StructureError):
        service.set_wall_elevation(wall.id, edge="start", z=11)
    with pytest.raises(StructureError):
        service.set_wall_elevation(wall.id, edge="end", z=-1)
    assert service.structures[wall.id] == wall and blocking(service, 10) == wall


def test_walls_need_a_platform_footprint_beside_them_at_any_elevation():
    geometry = PlatformService(state_file=None, grid_size=10)
    geometry.platforms = {}
    geometry.mutate(None, dict(name="Pad", startX=2, startY=2, endX=4, endY=4, z=40))
    service = structures(geometry)
    # A wall in the air above the pad's footprint can block a ramp.
    wall = service.add_wall(placer(4, 4, 0), preset_id="solid", direction="east")
    assert (wall.startZ, wall.endZ) == (0, 0)
    service.slide_wall_elevation(wall.id, z=200)
    with pytest.raises(StructureError, match="outside"):
        service.slide_wall(wall.id, delta=2)
    with pytest.raises(StructureError, match="outside"):
        service.add_wall(placer(7, 7, 40), preset_id="solid", direction="east")


# Doors at one exact elevation


def door(identity: str, offset: int, z: int, **values) -> WallDoor:
    return WallDoor(id=identity, offset=offset, z=z, title=identity.title(), **values)


def with_doors(service: StructureService, wall: WallStructure, *doors) -> WallStructure:
    updated = wall.model_copy(update={"doors": list(doors)}, deep=True)
    service.validate_doors(updated)
    service.structures[wall.id] = updated
    return updated


def test_a_door_opens_only_its_own_elevation_of_a_tall_wall():
    service = structures()
    wall = with_doors(service, tall_east_wall(service), door("low", 0, 0, isOpen=True))
    assert blocking(service, 0) is None
    assert blocking(service, 40) is not None and blocking(service, 40).id == wall.id
    # A crossing between floors meets solid wall, not the door below.
    assert blocking(service, 0.5) is not None
    assert service.doors_crossed_for_moves([(4, 4, 5, 4, 0)]) == {(wall.id, "low")}
    assert service.doors_crossed_for_moves([(4, 4, 5, 4, 40)]) == frozenset()

    both = with_doors(
        service, wall, door("low", 0, 0), door("high", 0, 40, isOpen=True)
    )
    assert blocking(service, 0).id == both.id and blocking(service, 40) is None
    assert list(service.door_positions(both)) == []


@pytest.mark.parametrize(
    "doors, message",
    [
        ((door("a", 0, 0), door("b", 0, 0)), "Remove the door"),
        ((door("a", 0, 41),), "Remove the door"),
        ((door("a", 0, 20),), "walkable tiles"),
    ],
)
def test_doors_need_a_free_supported_elevation_inside_the_wall(doors, message):
    service = structures()
    wall = tall_east_wall(service)
    with pytest.raises(StructureError, match=message):
        with_doors(service, wall, *doors)


def test_door_choices_iterate_platform_levels_inside_the_span():
    service = structures()
    wall = tall_east_wall(service, -5, 100)
    wall = service.set_wall_endpoint(wall.id, endpoint="end", coordinate=5)
    assert list(service.door_positions(wall)) == [(4, 0), (4, 40), (5, 0), (5, 40)]
    wall = with_doors(service, wall, door("low", 1, 0))
    assert list(service.door_positions(wall)) == [(4, 0), (4, 40), (5, 40)]


def test_elevation_edits_keep_doors_inside_and_slide_carries_them():
    service = structures()
    wall = with_doors(service, tall_east_wall(service), door("low", 0, 0))
    with pytest.raises(StructureError, match="Remove the door"):
        service.set_wall_elevation(wall.id, edge="start", z=1)
    with pytest.raises(StructureError, match="walkable tiles"):
        service.slide_wall_elevation(wall.id, z=1)
    moved = service.slide_wall_elevation(wall.id, z=40)
    assert (moved.startZ, moved.endZ) == (40, 80)
    assert [(entry.id, entry.offset, entry.z) for entry in moved.doors] == [
        ("low", 0, 40)
    ]


def test_legacy_walls_restore_as_one_plane_and_doors_take_its_floor(tmp_path):
    service = structures()
    common = dict(startX=5, startY=4, orientation="vertical", length=1)
    service.restore_state(
        [
            {"id": "tall", "floorZ": 0, "height": 40, **common},
            {
                "id": "upper",
                "floorZ": 40,
                **common,
                "doors": [{"id": "door", "offset": 0, "title": "Door"}],
            },
        ]
    )
    tall, upper = service.structures["tall"], service.structures["upper"]
    assert (tall.startZ, tall.endZ, upper.startZ, upper.endZ) == (0, 0, 40, 40)
    assert upper.doors[0].z == 40
    assert blocking(service, 20) is None
    saved = service.dump_state()
    assert all("floorZ" not in entry and "height" not in entry for entry in saved)
    assert saved[1]["doors"][0]["z"] == 40
    # Live packets and models have no compatibility path.
    with pytest.raises(ValueError):
        WallStructure.model_validate({"id": "old", "floorZ": 0, **common})


def test_checkpoints_restore_legacy_walls_as_single_planes(tmp_path):
    path = tmp_path / "items.json"
    store, *_ = create_store(path)
    identity = store.capture("Old walls", "builder")["id"]
    directory = store.root / identity
    manifest_path = directory / "manifest.json"
    manifest = json.loads(manifest_path.read_text(encoding="utf-8"))
    records = [
        {
            "id": "wall",
            "floorZ": 7,
            "height": 40,
            "startX": 4,
            "startY": 5,
            "orientation": "horizontal",
            "length": 1,
            "doors": [{"id": "door", "offset": 0}],
            "doorPins": {},
        }
    ]
    (directory / "structures.json").write_text(json.dumps(records), encoding="utf-8")
    manifest["counts"]["structures"] = 1
    manifest["checksums"]["structures"] = storage._digest(records)
    manifest_path.write_text(json.dumps(manifest), encoding="utf-8")
    store, _, walls, _, _ = create_store(path)
    preview = store.preview(identity)
    store.restore(identity, preview["worldRevision"], "builder")
    wall = walls.structures["wall"]
    assert (wall.startZ, wall.endZ, wall.doors[0].z) == (7, 7, 7)


# Acoustic rays


def evaluator(*walls: WallStructure) -> AcousticEvaluator:
    service = StructureService(state_file=None, grid_size=100, presets={})
    for wall in walls:
        service._insert(wall)
    return AcousticEvaluator(service, {})


def acoustic_wall(start, end, **values) -> WallStructure:
    return WallStructure.model_validate(
        dict(
            id="wall",
            startZ=start,
            endZ=end,
            startX=2,
            startY=0,
            orientation="vertical",
            length=3,
        )
        | values
    )


def point(x, y, z):
    return AcousticPoint(x, y, z, f"floor:{int(z // 1)}")


@pytest.mark.parametrize(
    "span, blocked",
    [((0, 0), False), ((10, 14), False), ((15, 15), True), ((10, 20), True)],
)
def test_sound_meets_the_wall_where_the_sloped_ray_crosses_it(span, blocked):
    # The ray rises 40 over 4 squares and crosses the x=1.5 plane at 15.
    paths = evaluator(acoustic_wall(*span))
    low, high = point(0, 1, 0), point(4, 1, 40)
    assert paths.can_transmit(low, high) is not blocked
    assert paths.evaluate(high, low) == paths.evaluate(low, high)


def test_ray_hits_the_exact_top_even_when_the_crossing_fraction_repeats():
    # At x=16.5 the elevation is -1, exactly on the top of the wall.
    paths = evaluator(acoustic_wall(-5, -1, startX=17))
    a, b = point(1, 0, -32), point(31, 0, 28)
    assert paths.evaluate(a, b).gain == paths.evaluate(b, a).gain == 0


def test_sound_passes_above_and_below_a_wall_on_one_floor():
    paths = evaluator(acoustic_wall(0, 0))
    assert not paths.can_transmit(point(0, 1, 0), point(4, 1, 0))
    assert paths.can_transmit(point(0, 1, 40), point(4, 1, 40))
    assert paths.can_transmit(point(0, 1, -1), point(4, 1, -1))
    # A fractional rider position is not truncated to its floor.
    assert paths.can_transmit(point(0, 1, 0.5), point(4, 1, 0.5))
    assert not evaluator(acoustic_wall(0, 1)).can_transmit(
        point(0, 1, 0.5), point(4, 1, 0.5)
    )


def test_a_door_only_opens_the_ray_at_its_own_elevation():
    open_low = acoustic_wall(
        0, 40, length=1, startY=1, doors=[door("low", 0, 0, isOpen=True)]
    )
    paths = evaluator(open_low)
    assert paths.can_transmit(point(0, 1, 0), point(4, 1, 0))
    assert not paths.can_transmit(point(0, 1, 40), point(4, 1, 40))


def test_corner_crossings_use_the_interpolated_elevation():
    vertical = acoustic_wall(10, 10, startX=1, startY=0, length=1)
    horizontal = acoustic_wall(
        10, 10, id="h", startX=0, startY=1, length=1, orientation="horizontal"
    )
    paths = evaluator(vertical, horizontal)
    # The diagonal ray reaches the shared corner halfway up, at 10.
    assert not paths.can_transmit(point(0, 0, 0), point(1, 1, 20))
    assert paths.can_transmit(point(0, 0, 0), point(1, 1, 40))
    assert paths.evaluate(point(1, 1, 20), point(0, 0, 0)) == paths.evaluate(
        point(0, 0, 0), point(1, 1, 20)
    )


async def test_corner_door_opens_one_diagonal_route_only_at_its_elevation(grid):
    service = grid.server.structure_service
    wall = raise_wall(grid, grid.wall("brick", 4, 4, 0, "east"), 0, 40)
    wall = service.resize_wall(wall.id, endpoint="end", delta=1)
    wall = with_doors(service, wall, door("gate", 0, 0))
    paths = AcousticEvaluator(service, {})
    walker = grid.join("Walker", 4, 4)
    low, high = point(4, 4, -1), point(5, 5, 1)
    await grid.step(walker, 1, 1)
    assert position(walker) == (4, 4, 0)
    assert paths.evaluate(low, high).gain == 0

    assert [a["label"] for a in available_actions(service, walker)] == ["Gate, east"]
    assert (await grid.use_door(walker, wall)).ok
    await grid.step(walker, 1, 1)
    assert position(walker) == (5, 5, 0)
    await grid.step(walker, -1, -1)
    assert position(walker) == (4, 4, 0)
    # The ray grazes the remaining endpoint only when it crosses at the doorway.
    assert paths.evaluate(low, high).gain == paths.evaluate(high, low).gain == 0.5
    assert paths.evaluate(point(4, 4, 0), high).gain == 0
    upstairs = grid.join("Upstairs", 5, 5, 40)
    await grid.step(upstairs, -1, -1)
    assert position(upstairs) == (5, 5, 40)


async def test_edit_refreshes_stationary_voice_and_radio_paths_between_floors(
    make_world,
):
    world = make_world(
        structure_presets=PRESETS,
        hearing_radius=80,
        livekit_url="wss://voice.example.test",
        livekit_api_key="test-key",
        livekit_api_secret="test-secret-of-sufficient-length",
    )
    builder = world.join("Builder", x=0, y=0)
    speaker = world.join("Speaker", x=2, y=0, z=40)
    item = emitter(world, speaker)
    item.params["emitRange"] = 80
    wall = world.server.structure_service.add_wall(
        builder, preset_id="brick", direction="east"
    )

    def gains(packet):
        return [u.gain for u in packet.upserts if u.id == f"item:{item.id}:emit"]

    assert gains(initialize(world, builder)) == [1]
    await publish(world, speaker)
    assert latest(world, builder).allowedListenerIds == [speaker.id]
    prior = await request(world, builder, kind="wall", targetId=wall.id)
    # The ray meets the first wall plane at elevation 10.
    for top, gain, permitted in ((10, 0, []), (9, 1, [speaker.id])):
        prior = await edit(world, builder, prior, "endZ", top)
        assert prior.ok, prior.message
        assert latest(world, builder).allowedListenerIds == permitted
        assert latest(world, speaker).allowedListenerIds == (
            [builder.id] if permitted else []
        )
        assert gains(
            world.transport.last_packet_of_type(builder, WorldAcousticsPacket)
        ) == [gain]


# Landmarks


def test_nearest_points_clamp_to_the_span_and_doors_use_their_own_elevation():
    wall = acoustic_wall(10, 20, doors=[door("high", 1, 20)])
    assert nearest_point(wall, 0, 1, 0) == (2, 1, 10)
    assert nearest_point(wall, 0, 1, 15) == (2, 1, 15)
    assert nearest_point(wall, 0, 1, 99) == (2, 1, 20)
    assert nearest_point(DoorLandmark(wall, wall.doors[0]), 0, 0, 0) == (2, 1, 20)


# Movement through real packets


@pytest.fixture
def grid(make_world, tmp_path, monkeypatch):
    world = make_world(state_file=tmp_path / "items.json", structure_presets=PRESETS)
    return Grid(world, monkeypatch, tmp_path)


def raise_wall(grid, wall, start, end):
    service = grid.server.structure_service
    wall = service.slide_wall_elevation(wall.id, z=start)
    return service.set_wall_elevation(wall.id, edge="end", z=end)


async def test_walking_meets_a_tall_wall_on_every_floor_it_spans(grid):
    wall = raise_wall(grid, grid.wall("brick", 10, 10, 0, "east"), 0, 40)
    for z in (0, 40):
        walker = grid.join(f"Walker {z}", 10, 10, z)
        await grid.step(walker, 1)
        assert position(walker) == (10, 10, z)
        assert grid.sounds(walker) == [("/sounds/brick.ogg", z, f"floor:{z}")]
    grid.server.structure_service.set_wall_elevation(wall.id, edge="end", z=39)
    walker = grid.join("Upper", 10, 10, 40)
    await grid.step(walker, 1)
    assert position(walker) == (11, 10, 40)


@pytest.mark.parametrize(
    "span, stopped",
    [((11, 11), True), ((0, 11), True), ((11, 40), True), ((12, 13), False)],
)
async def test_a_mid_air_wall_stops_a_climb_where_the_flight_crosses_it(
    grid, span, stopped
):
    # Grand stairs cross the x=10.5 plane halfway between 10 and 12, at 11.
    assert (await grid.create()).ok
    raise_wall(grid, grid.wall("brick", 10, 10, 0, "east"), *span)
    walker = grid.join("Walker", 5, 10)
    listener = grid.join("Listener", 10, 10, 10)
    await grid.flight(walker, "up", 6)
    if not stopped:
        assert position(walker) == (11, 10, 12)
        return
    assert position(walker) == (10, 10, 10)
    # The climber hears the contact where they stand; others hear it at the crossing.
    assert [
        (packet.sound, packet.x, packet.y, packet.z, packet.acousticZoneId)
        for packet in grid.transport.packets_of_type(walker, WorldSoundPacket)
        if "/steps/" not in packet.sound
    ] == [("/sounds/brick.ogg", 10, 10, 10, "floor:10")]
    assert [
        (packet.sound, packet.x, packet.y, packet.z, packet.acousticZoneId)
        for packet in grid.transport.packets_of_type(listener, WorldSoundPacket)
        if "/steps/" not in packet.sound
    ] == [("/sounds/brick.ogg", 10, 10, 11, "floor:11")]
    assert (await grid.location(walker)).endswith("Structures: Brick east.")
    # Coming down meets the same crossing from above.
    walker.x, walker.z, walker.incline_id, walker.incline_progress = 25, 40, None, None
    await grid.flight(walker, "down", 20)
    assert position(walker) == (11, 10, 12)
    assert (await grid.location(walker)).endswith("Structures: Brick west.")


@pytest.mark.parametrize(
    "stride, rise, length, wall_x, span, up_stop, down_stop",
    [
        # Half-square strides cross the x=6.5 plane on the step reaching 6.5.
        (5, 10, 4, 7, (3, 3), (6, 2, 2), (6, 2, 3)),
        # Three-square strides cross three planes in one step, at 0.5, 1.5 and 2.5.
        (30, 30, 2, 7, (1, 2), (5, 2, 0), (8, 2, 3)),
        (30, 30, 2, 7, (2, 3), (11, 2, 6), (5, 2, 0)),
    ],
)
async def test_fractional_and_long_strides_check_every_crossed_plane(
    grid, stride, rise, length, wall_x, span, up_stop, down_stop
):
    top = rise * length // 10
    end_x = 5 + stride * length // 10
    grid.platform(top, name="Top", startX=end_x, endX=end_x + 2, startY=2, endY=2)
    created = await grid.create(
        name="Ramp",
        startY=2,
        length=length,
        stepLengthTenths=stride,
        heightChangeTenths=rise,
    )
    assert created.ok, created.message
    raise_wall(grid, grid.wall("brick", wall_x - 1, 2, 0, "east"), *span)
    walker = grid.join("Walker", 5, 2)
    await grid.flight(walker, "up", length)
    assert position(walker) == up_stop
    walker.x, walker.y, walker.z = end_x, 2, top
    walker.incline_id = walker.incline_progress = None
    await grid.flight(walker, "down", length)
    assert position(walker) == down_stop


async def test_long_stride_contact_is_heard_beside_the_crossed_edge(grid):
    created = await grid.create(
        name="Ramp", startY=2, length=2, stepLengthTenths=30, heightChangeTenths=30
    )
    assert created.ok, created.message
    wall = raise_wall(grid, grid.wall("brick", 6, 2, 0, "east"), 1, 2)
    grid.server.sound_library.resources["impact"] = SoundResource(
        id="impact",
        name="Impact",
        source="link",
        kind="recording",
        url="https://audio.example/impact.ogg",
        volume=35,
    )
    editor = await request(grid.world, grid.builder, kind="wall", targetId=wall.id)
    assert (
        await edit(grid.world, grid.builder, editor, "contactSound", "sound:impact")
    ).ok
    walker = grid.join("Walker", 5, 2)
    listener = grid.join("Observer", 6, 1)
    other = grid.join("Other", 7, 1)
    await grid.page(walker, "up")
    for player, origin in (
        (walker, (5, 2, 0)),
        (listener, (6, 2, 1.5)),
        (other, (6, 2, 1.5)),
    ):
        assert [
            (p.sound, p.gain, position(p))
            for p in grid.transport.packets_of_type(player, WorldSoundPacket)
        ] == [("https://audio.example/impact.ogg", 0.35, origin)]


async def test_one_square_steps_keep_landing_walls_without_repeating_contact(grid):
    grid.platform(3, name="Dais", startX=6, endX=8, startY=10, endY=12)
    for name, y in (("Brick step", 10), ("Curtain step", 12)):
        created = await grid.create(
            name=name, startY=y, length=1, heightChangeTenths=30
        )
        assert created.ok, created.message
    # Each wall covers both landings and the crossing between them.
    raise_wall(grid, grid.wall("brick", 5, 10, 0, "east"), 0, 3)
    raise_wall(grid, grid.wall("curtain", 5, 12, 0, "east"), 0, 3)
    walker = grid.join("Walker", 5, 10)
    listener = grid.join("Listener", 4, 12)
    assert (await grid.location(walker)).endswith("Structures: Brick east.")
    await grid.page(walker, "up")
    assert position(walker) == (5, 10, 0)
    assert grid.sounds(walker) == [("/sounds/brick.ogg", 0, "floor:0")]
    walker.y = 12
    await grid.page(walker, "up")
    assert position(walker) == (6, 12, 3)
    assert grid.sounds(walker) == [("/sounds/curtain.ogg", 3, "floor:3")]
    assert grid.sounds(listener) == [("/sounds/curtain.ogg", 0, "floor:0")]


async def test_doors_on_one_wall_are_offered_used_and_heard_on_their_own_floor(grid):
    service = grid.server.structure_service
    wall = raise_wall(grid, grid.wall("brick", 10, 10, 0, "east"), 0, 40)
    wall = with_doors(service, wall, door("low", 0, 0), door("high", 0, 40))
    low = grid.join("Low", 10, 10, 0)
    high = grid.join("High", 10, 10, 40)
    near = grid.join("Near", 12, 10, 40)
    assert [target["doorId"] for target in available_actions(service, low)] == ["low"]
    assert [target["doorId"] for target in available_actions(service, high)] == ["high"]
    assert (await grid.location(high)).endswith(
        "Structures: High, east, closed, unlocked."
    )
    grid.transport.clear()
    opened = await grid.reply(
        high,
        DoorActionResultPacket,
        type="door_action",
        structureId=wall.id,
        doorId="high",
        action="interact",
        revision=0,
    )
    assert opened.ok, opened.message
    assert [
        (packet.sound, packet.x, packet.y, packet.z, packet.acousticZoneId)
        for packet in grid.transport.packets_of_type(near, WorldSoundPacket)
    ] == [("/sounds/door_open.ogg", 11, 10, 40, "floor:40")]
    await grid.step(low, 1)
    assert position(low) == (10, 10, 0)
    await grid.step(high, 1)
    assert position(high) == (11, 10, 40)


# World Builder editing


async def authoring(grid, client, **values):
    return await grid.reply(
        client,
        BuilderAuthoringResultPacket,
        type="builder_authoring",
        requestId="vertical",
        **{"action": "inspect", **values},
    )


def row(result, key):
    return next(entry for entry in result.fields if entry["id"] == key)


async def test_wall_elevations_are_edited_through_shared_fields(grid):
    builder = grid.builder
    wall = grid.wall("brick", 10, 10, 0, "east")
    inspected = await authoring(grid, builder, kind="wall", targetId=wall.id)
    assert [row(inspected, key)["value"] for key in ("startZ", "endZ", "slideZ")] == [
        0,
        0,
        0,
    ]
    raised = await authoring(
        grid,
        builder,
        kind="wall",
        targetId=wall.id,
        action="set",
        expectedRevision=inspected.revision,
        field="endZ",
        value=40,
    )
    assert raised.ok, raised.message
    assert (raised.entity["startZ"], raised.entity["endZ"]) == (0, 40)
    assert row(raised, "slideZ")["displayValue"] == "0 to 40"
    stale = await authoring(
        grid,
        builder,
        kind="wall",
        targetId=wall.id,
        action="set",
        expectedRevision=inspected.revision,
        field="endZ",
        value=10,
    )
    assert not stale.ok and "changed" in stale.message
    assert grid.server.structure_service.structures[wall.id].endZ == 40

    # Placement offers each free edge and floor; creation echoes the opaque choice.
    options = raised.placement["options"]
    assert len({option["id"] for option in options}) == len(options) == 2
    assert [option["label"] for option in options] == [
        "Edge 1, 11, 10, elevation 0",
        "Edge 1, 11, 10, elevation 40",
    ]
    created = await authoring(
        grid,
        builder,
        kind="door",
        action="create",
        parentId=wall.id,
        expectedRevision=raised.revision,
        value=options[1]["id"],
    )
    assert created.ok, created.message
    made = grid.server.structure_service.structures[wall.id].doors
    assert [(entry.offset, entry.z) for entry in made] == [(0, 40)]
    current = await authoring(grid, builder, kind="wall", targetId=wall.id)
    for value in (options[1]["id"], 11, "not-offered"):
        refused = await authoring(
            grid,
            builder,
            kind="door",
            action="create",
            parentId=wall.id,
            expectedRevision=current.revision,
            value=value,
        )
        assert not refused.ok
    assert len(grid.server.structure_service.structures[wall.id].doors) == 1

    # The door limits trimming, and sliding carries it with the wall.
    assert row(current, "endZ")["range"]["min"] == 40
    trimmed = await authoring(
        grid,
        builder,
        kind="wall",
        targetId=wall.id,
        action="set",
        expectedRevision=current.revision,
        field="endZ",
        value=39,
    )
    assert not trimmed.ok
    slid = await authoring(
        grid,
        builder,
        kind="wall",
        targetId=wall.id,
        action="set",
        expectedRevision=current.revision,
        field="slideZ",
        value=-40,
    )
    assert slid.ok, slid.message
    moved = grid.server.structure_service.structures[wall.id]
    assert (moved.startZ, moved.endZ, moved.doors[0].z) == (-40, 0, 0)
    assert moved.doors[0].id == made[0].id

    # A confirmation opened upstairs must not delete the door after it moves.
    deletion = await grid.reply(
        builder,
        DoorActionResultPacket,
        type="door_action",
        action="remove",
        structureId=wall.id,
        doorId=made[0].id,
        revision=made[0].revision,
    )
    assert not deletion.ok and deletion.message == "Door changed. Review and retry."
    assert grid.server.structure_service.structures[wall.id].doors[0].z == 0


async def test_elevation_edits_are_refused_without_permission_or_into_another_wall(
    grid,
):
    builder = grid.builder
    lower = grid.wall("brick", 10, 10, 0, "east")
    grid.wall("brick", 10, 10, 40, "east")
    inspected = await authoring(grid, builder, kind="wall", targetId=lower.id)
    overlap = await authoring(
        grid,
        builder,
        kind="wall",
        targetId=lower.id,
        action="set",
        expectedRevision=inspected.revision,
        field="endZ",
        value=40,
    )
    assert not overlap.ok and "already occupies" in overlap.message
    guest = grid.join("Guest", 1, 1, role="user", permissions=set())
    denied = await authoring(
        grid,
        guest,
        kind="wall",
        targetId=lower.id,
        action="set",
        expectedRevision=inspected.revision,
        field="endZ",
        value=10,
    )
    assert not denied.ok
    assert grid.server.structure_service.structures[lower.id].endZ == 0


async def test_placement_prefers_a_nearby_edge_over_a_distant_floor(grid):
    service = grid.server.structure_service
    wall = raise_wall(grid, grid.wall("brick", 30, 30, 0, "north"), 0, 40)
    wall = service.set_wall_endpoint(wall.id, endpoint="end", coordinate=31)
    wall = with_doors(service, wall, door("low", 0, 0))
    result = await authoring(grid, grid.builder, kind="wall", targetId=wall.id)
    assert result.placement["displayValue"] == "31, 31, 0"
    assert row(result, "slide")["label"] == "Slide Y"


async def test_reachable_doors_on_both_landings_are_distinguished_by_elevation(grid):
    grid.platform(3, name="Step", startX=5, endX=8, startY=10, endY=12)
    created = await grid.create(name="Step", length=1, heightChangeTenths=30)
    assert created.ok, created.message
    service = grid.server.structure_service
    wall = raise_wall(grid, grid.wall("brick", 5, 10, 0, "east"), 0, 3)
    with_doors(
        service,
        wall,
        WallDoor(id="low", offset=0, z=0),
        WallDoor(id="high", offset=0, z=3),
    )
    walker = grid.join("Walker", 5, 10)
    assert [entry["label"] for entry in available_actions(service, walker)] == [
        "Door, east, elevation 0",
        "Door, east, elevation 3",
    ]
    assert (await grid.location(walker)).endswith(
        "Structures: Door, east, elevation 0, closed, unlocked, Door, east, elevation 3, closed, unlocked."
    )


@pytest.mark.parametrize(
    "x1,x2,z1,z2", [(1.2, 1.8, 0.1, 1.9), (1.3, 2.1, 0, 4), (1.5, 1, 1, 0)]
)
def test_rays_from_incline_positions_cross_at_the_exact_elevation(x1, x2, z1, z2):
    # Each ray meets the x=1.5 plane at z=1, including a rider on the plane.
    paths = evaluator(acoustic_wall(1, 1))
    a, b = point(x1, 1, z1), point(x2, 1, z2)
    assert paths.evaluate(a, b).gain == paths.evaluate(b, a).gain == 0
    assert paths.can_transmit(a, point(x2, 1, z2 + 1)) is (x1 != 1.5)


async def on_fractional_step(grid):
    grid.platform(4, startX=6, endX=8, startY=2, endY=2)
    assert (
        await grid.create(startY=2, length=5, stepLengthTenths=4, heightChangeTenths=8)
    ).ok
    rider = grid.join("Rider", 7, 2, 4)
    await grid.page(rider, "down")
    assert grid.server.incline_service.spatial_position(rider) == (6.6, 2, 3.2)
    return rider


async def test_door_cue_stays_on_fractional_riders_side(grid):
    rider = await on_fractional_step(grid)
    wall = raise_wall(grid, grid.wall("brick", 6, 2, 0, "east"), 0, 4)
    wall = with_doors(grid.server.structure_service, wall, door("door", 0, 4))
    for sound in ["/sounds/door_open.ogg", "/sounds/door_close.ogg"]:
        assert (await grid.use_door(rider, wall)).ok
        cue = grid.transport.last_packet_of_type(rider, WorldSoundPacket)
        assert cue.sound == sound
        assert (position(cue.acousticPlan), cue.acousticPlan.gain) == ((7, 2, 3.2), 1)


async def test_contact_stays_on_fractional_riders_side(grid):
    rider = await on_fractional_step(grid)
    same = grid.join("Same", 7, 2, 3)
    opposite = grid.join("Opposite", 6, 2, 3)
    raise_wall(grid, grid.wall("brick", 6, 2, 0, "east"), 3, 3)
    await grid.page(rider, "down")
    assert grid.server.incline_service.spatial_position(rider) == (6.6, 2, 3.2)
    cue = grid.transport.last_packet_of_type(same, WorldSoundPacket)
    assert (position(cue.acousticPlan), cue.acousticPlan.gain) == ((7, 2, 3), 1)
    assert (
        grid.transport.last_packet_of_type(opposite, WorldSoundPacket).acousticPlan.gain
        == 0
    )


async def test_open_landing_door_does_not_silence_curtain_contact(grid):
    grid.platform(3, startX=6, endX=8, startY=10, endY=12)
    assert (await grid.create(length=1, heightChangeTenths=30)).ok
    wall = raise_wall(grid, grid.wall("curtain", 5, 10, 0, "east"), 0, 3)
    with_doors(grid.server.structure_service, wall, door("door", 0, 0, isOpen=True))
    walker = grid.join("Walker", 5, 10)
    observer = grid.join("Observer", 5, 11)
    await grid.page(walker, "up")
    assert position(walker) == (6, 10, 3)
    assert grid.sounds(observer) == [("/sounds/curtain.ogg", 3, "floor:3")]


@pytest.mark.parametrize(
    "z,direction,x,up,new_x,new_z",
    [(0, "east", 5, "up", 6, 2), (40, "west", 25, "down", 24, 38)],
)
async def test_landing_door_controls_its_stair_crossing_in_a_tall_wall(
    grid, z, direction, x, up, new_x, new_z
):
    assert (await grid.create()).ok
    wall = raise_wall(grid, grid.wall("brick", x, 10, z, direction), 0, 40)
    wall = with_doors(grid.server.structure_service, wall, door("landing", 0, z))
    walker = grid.join("Walker", x, 10, z)
    await grid.page(walker, up)
    assert position(walker) == (x, 10, z)
    assert (await grid.use_door(walker, wall)).ok
    await grid.page(walker, up)
    assert position(walker) == (new_x, 10, new_z)
    await grid.page(walker, "down" if up == "up" else "up")
    assert position(walker) == (x, 10, z)
    # The same edge stays solid for ordinary movement on the other floor.
    other = grid.join("Other", x, 10, 40 - z)
    await grid.step(other, new_x - x)
    assert position(other) == (x, 10, 40 - z)


async def test_stacked_doors_on_a_one_square_flight_must_both_be_open(grid):
    grid.platform(3, startX=5, endX=8, startY=10, endY=12)
    assert (await grid.create(length=1, heightChangeTenths=30)).ok
    wall = raise_wall(grid, grid.wall("brick", 5, 10, 0, "east"), 0, 3)
    wall = with_doors(
        grid.server.structure_service,
        wall,
        door("low", 0, 0, isOpen=True),
        door("high", 0, 3),
    )
    rider = grid.join("Walker", 5, 10)
    await grid.page(rider, "up")
    assert position(rider) == (5, 10, 0)
    opened = await grid.reply(
        rider,
        DoorActionResultPacket,
        type="door_action",
        structureId=wall.id,
        doorId="high",
        action="interact",
        revision=0,
    )
    assert opened.ok, opened.message
    await grid.page(rider, "up")
    assert position(rider) == (6, 10, 3)
    await grid.page(rider, "down")
    assert position(rider) == (5, 10, 0)


async def test_landing_door_does_not_clear_a_different_wall_on_the_same_edge(
    grid,
):
    assert (await grid.create()).ok
    grid.wall("brick", 5, 10, 0, "east", door="Landing", isOpen=True)
    grid.wall("brick", 5, 10, 1, "east")
    rider = grid.join("Walker", 5, 10)
    await grid.page(rider, "up")
    assert position(rider) == (5, 10, 0)


async def test_fractional_stride_checks_landing_at_its_plane(grid):
    grid.platform(4, startX=7, endX=8, startY=2, endY=2)
    assert (
        await grid.create(startY=2, length=4, stepLengthTenths=5, heightChangeTenths=10)
    ).ok
    grid.wall("brick", 5, 2, 0, "east")
    rider = grid.join("Rider", 5, 2)
    await grid.page(rider, "up")
    assert position(rider) == (5, 2, 0)
    assert grid.sounds(rider) == [("/sounds/brick.ogg", 0, "floor:0")]


@pytest.mark.parametrize(
    "stride,rise,length,steps,x,z,where",
    [
        (4, 8, 5, 1, 6, 4, (6.6, 2, 3.2)),
        (4, 8, 5, 3, 5, 0, (5.8, 2, 1.6)),
        (5, 10, 4, 1, 6, 4, (6.5, 2, 3)),
        (5, 10, 4, 3, 5, 0, (5.5, 2, 1)),
    ],
)
async def test_fractional_rider_needs_the_pin_on_the_protected_side(
    grid, stride, rise, length, steps, x, z, where
):
    grid.platform(4, startX=6, endX=8, startY=2, endY=2)
    assert (
        await grid.create(
            startY=2, length=length, stepLengthTenths=stride, heightChangeTenths=rise
        )
    ).ok
    rider = grid.join("Rider", 7, 2, 4)
    await grid.flight(rider, "down", steps)
    assert grid.server.incline_service.spatial_position(rider) == where
    service = grid.server.structure_service
    wall = raise_wall(grid, grid.wall("brick", x, 2, 0, "east"), 0, 4)
    with_doors(service, wall, door("gate", 0, z))
    view = await request(
        grid.world, grid.builder, kind="door", parentId=wall.id, targetId="gate"
    )
    keyed = await edit(grid.world, grid.builder, view, "pin", pin="0123")
    assert keyed.ok, keyed.message
    protected = await edit(grid.world, grid.builder, keyed, "keypadSides", "positive")
    assert protected.ok, protected.message
    current = service.structures[wall.id]
    reply = await grid.use_door(rider, current)
    assert reply.ok and reply.keypadActive and not current.doors[0].isOpen
    assert [action["label"] for action in available_actions(service, rider)] == [
        "Gate, west"
    ]
    assert (await grid.location(rider)).endswith(
        "Structures: Gate, west, closed, locked."
    )
    await grid.page(rider, "down")
    assert grid.server.incline_service.spatial_position(rider) == where


async def test_fractional_rider_cannot_reach_the_far_landing_across_a_wall(grid):
    rider = await on_fractional_step(grid)
    raise_wall(grid, grid.wall("brick", 6, 2, 0, "east"), 0, 4)
    lower = grid.wall("brick", 5, 2, 0, "east", door="Lower")
    assert (await grid.location(rider)).endswith("Structures: Brick west.")
    assert available_actions(grid.server.structure_service, rider) == []
    result = await grid.use_door(rider, lower)
    assert not result.ok and not lower.doors[0].isOpen


async def test_elevator_passenger_does_not_hear_walls_on_a_nearby_stair(grid):
    assert (await grid.create()).ok
    raise_wall(grid, grid.wall("brick", 5, 10, 0, "east"), 1, 2)
    cabin = make_elevator(grid.server, x=5, y=10)
    walker = grid.join("Walker", 5, 10)
    assert (await grid.location(walker)).endswith("Structures: Brick east.")
    set_elevator_membership(walker, cabin.id)
    assert (await grid.location(walker)) == "5, 10, 0, Ground floor."
