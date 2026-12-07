"""Continuous acoustic deltas retain blocked paths and scale with affected links."""

from app.acoustic_zones import client_position_packet
from app.models import (
    ItemRemovePacket,
    ItemUpsertPacket,
    StructureRemovePacket,
    WorldAcousticsPacket,
    StructureUpsertPacket,
    UserLeftPacket,
    WorldRestoredPacket,
    WorldAcousticSource,
    ElevatorPositionPacket,
    ElevatorAcousticPhase,
)
from app.world_audio_sources import (
    item_source_id,
    ambiance_source_id,
    travelator_source_id,
    sound_source_id,
)
import json
from pathlib import Path


def emitter(world, actor, *, x=2, y=0):
    item = world.server.item_service.default_item(actor, "radio_station")
    item.x, item.y = x, y
    item.params["emitSound"] = "/sounds/test.ogg"
    world.server.item_service.add_item(item)
    return item


def initialize(world, listener):
    return world.server.world_acoustics.project(listener, object())


async def test_blocked_sources_stay_subscribed_and_refresh_on_wall_removal(make_world):
    world = make_world(
        structure_presets={
            "solid": {"title": "Solid", "movementBlocked": True, "soundTransmission": 0}
        }
    )
    listener = world.join("Listener", x=0, y=0)
    source = emitter(world, listener)
    wall = world.server.structure_service.add_wall(
        listener, preset_id="solid", direction="east"
    )
    packet = initialize(world, listener)
    assert packet.reset
    assert packet.upserts[0].id == f"item:{source.id}:emit"
    assert packet.upserts[0].gain == 0
    world.server.structure_service.remove(wall.id)
    await world.server.delivery.broadcast(
        StructureRemovePacket(type="structure_remove", structureId=wall.id)
    )
    packet = world.transport.last_packet_of_type(listener, WorldAcousticsPacket)
    assert packet.upserts[0].gain == 1
    assert not packet.reset


async def test_moved_listener_only_recomputes_local_candidates(make_world):
    world = make_world()
    listeners = [world.join(f"Listener {i}", x=i * 100, y=0) for i in range(30)]
    for listener in listeners:
        for offset in range(3):
            emitter(world, listener, x=listener.x + offset, y=1)
    projection = world.server.world_acoustics
    for listener in listeners:
        initialize(world, listener)
    before = projection.plan_count
    listeners[0].x = 1
    await world.server.delivery.broadcast(client_position_packet(listeners[0]))
    assert projection.plan_count - before == 3
    # No source position or wall/cabin plan changed, so this movement serializes nothing.
    assert not world.transport.packets_of_type(listeners[0], WorldAcousticsPacket)


async def test_source_edit_only_updates_subscribers_and_deletion_releases_paths(
    make_world,
):
    world = make_world()
    local = world.join("Local", x=0, y=0)
    far = world.join("Far", x=30, y=0)
    source = emitter(world, local)
    initialize(world, local)
    initialize(world, far)
    projection = world.server.world_acoustics
    before = projection.plan_count
    source.x += 1
    await world.server.delivery.broadcast(
        ItemUpsertPacket(type="item_upsert", item=source)
    )
    assert projection.plan_count - before == 1
    assert not world.transport.packets_of_type(far, WorldAcousticsPacket)
    world.server.item_service.remove_item(source.id)
    await world.server.delivery.broadcast(
        ItemRemovePacket(type="item_remove", itemId=source.id)
    )
    assert world.transport.last_packet_of_type(
        local, WorldAcousticsPacket
    ).removedIds == [f"item:{source.id}:emit"]
    assert not projection.paths._entries
    assert not projection.subscribers


async def test_unrelated_item_edit_does_not_invalidate_paths(make_world):
    world = make_world()
    listener = world.join("Listener", x=0, y=0)
    emitter(world, listener)
    initialize(world, listener)
    item = world.server.item_service.default_item(listener, "piano")
    item.x = 10000
    world.server.item_service.add_item(item)
    projection = world.server.world_acoustics
    before = projection.plan_count, projection.serialized_count
    await world.server.delivery.broadcast(
        ItemUpsertPacket(type="item_upsert", item=item)
    )
    assert (projection.plan_count, projection.serialized_count) == before


def test_nearest_bounds_and_served_floor_anchor_matches_device(make_world):
    world = make_world()
    listener = world.join("Listener", x=10, y=12, z=40)
    item = emitter(world, listener, x=0)
    item.endX, item.endY = 30, 20
    item.params["floorZs"] = [0, 40]
    packet = initialize(world, listener)
    assert (packet.upserts[0].x, packet.upserts[0].y, packet.upserts[0].z) == (
        10,
        12,
        40,
    )
    assert packet.upserts[0].acousticZoneId == "floor:40"


def test_identity_contract_matches_browser_fixture():
    cases = json.loads(
        (
            Path(__file__).parents[2]
            / "client/src/audio/world-audio-identities.fixture.json"
        ).read_text()
    )
    for case in cases:
        actual = (
            item_source_id(case["owner"], case["role"])
            if case["kind"] == "item"
            else ambiance_source_id(case["owner"])
            if case["kind"] == "ambiance"
            else travelator_source_id(case["owner"])
            if case["kind"] == "peer"
            else sound_source_id(case["owner"])
        )
        assert actual == case["id"]


async def test_far_geometry_edit_does_not_retrace_or_serialize(make_world, monkeypatch):
    world = make_world(
        structure_presets={
            "solid": {"title": "Solid", "movementBlocked": True, "soundTransmission": 0}
        }
    )
    local = world.join("Local", x=0, y=0)
    far = world.join("Far", x=30, y=0)
    emitter(world, local)
    initialize(world, local)
    initialize(world, far)
    wall = world.server.structure_service.add_wall(
        far, preset_id="solid", direction="east"
    )
    projection = world.server.world_acoustics
    before = projection.plan_count, projection.serialized_count
    await world.server.delivery.broadcast(
        StructureUpsertPacket(type="structure_upsert", structure=wall)
    )
    assert (projection.plan_count, projection.serialized_count) == before


async def test_restore_and_reconnect_reset_and_release_old_subscriptions(make_world):
    world = make_world()
    listener = world.join("Listener", x=0, y=0)
    item = emitter(world, listener)
    initialize(world, listener)
    world.server.item_service.remove_item(item.id)
    await world.server.delivery.broadcast(
        WorldRestoredPacket(
            type="world_restored", items=[], structures=[], regions=[], ambiances=[]
        )
    )
    reset = world.transport.last_packet_of_type(listener, WorldAcousticsPacket)
    assert reset.reset and reset.upserts == []
    assert not world.server.world_acoustics.paths._entries
    world.server.clients.pop(listener.websocket)
    replacement = world.join("Replacement", x=0, y=0)
    await world.server.delivery.broadcast(
        UserLeftPacket(type="user_left", id=listener.id)
    )
    assert listener.id not in world.server.world_acoustics.listeners
    assert (
        initialize(world, replacement) is None
    )  # Already initialized by the user-left delivery.


async def test_carried_instrument_and_travelator_follow_stable_owner_identity(
    make_world,
):
    world = make_world()
    listener = world.join("Listener", x=0, y=0)
    carrier = world.join("Carrier", x=2, y=0, riding_travelator_id="belt")
    item = world.server.item_service.default_item(listener, "piano")
    item.carrierId = carrier.id
    world.server.item_service.add_item(item)
    packet = initialize(world, listener)
    positions = {entry.id: entry.x for entry in packet.upserts}
    assert positions[f"item:{item.id}:instrument"] == 2
    assert positions[f"peer:{carrier.id}:travelator"] == 2
    carrier.x = 3
    await world.server.delivery.broadcast(client_position_packet(carrier))
    packet = world.transport.last_packet_of_type(listener, WorldAcousticsPacket)
    assert {entry.id: entry.x for entry in packet.upserts} == {
        f"item:{item.id}:instrument": 3,
        f"peer:{carrier.id}:travelator": 3,
    }


def test_unchanged_listener_plan_never_serializes_or_enumerates_world(
    make_world, monkeypatch
):
    world = make_world()
    listener = world.join("Listener", x=0, y=0)
    emitter(world, listener)
    initialize(world, listener)

    class NoScan(dict):
        def values(self):
            raise AssertionError("Movement enumerated the world")

    world.server.item_service.items = NoScan(world.server.items)

    def fail_dump(*_args, **_kwargs):
        raise AssertionError("Unchanged plan serialized")

    monkeypatch.setattr(WorldAcousticSource, "model_dump", fail_dump)
    listener.x = 1
    assert (
        world.server.world_acoustics.project(listener, client_position_packet(listener))
        is None
    )


async def test_cabin_movement_and_door_phases_refresh_only_dependent_paths(
    make_world, monkeypatch
):
    world = make_world()
    listener = world.join("Listener", x=0, y=0)
    cabin = world.server.item_service.default_item(listener, "elevator")
    cabin.x, cabin.y = 2, 0
    cabin.params["currentZ"] = 0
    cabin.params["state"] = "idle"
    world.server.item_service.add_item(cabin)
    monkeypatch.setattr(
        world.server.item_runtime,
        "acoustic_phase",
        lambda item: item.elevatorAcousticPhase,
    )
    initial = initialize(world, listener)
    assert initial.upserts[0].id == f"item:{cabin.id}:cabin"
    assert initial.upserts[0].barriers[0].soundTransmission == 0.25
    cabin.params["state"] = "opening"
    cabin.elevatorAcousticPhase = ElevatorAcousticPhase(
        id=7, state="opening", elapsedMs=200, durationMs=1000
    )
    await world.server.delivery.broadcast(
        ItemUpsertPacket(type="item_upsert", item=cabin)
    )
    packet = world.transport.last_packet_of_type(listener, WorldAcousticsPacket)
    assert packet.upserts[0].barriers[0].phase.id == 7
    await world.server.delivery.broadcast(ElevatorPositionPacket(itemId=cabin.id, z=3))
    packet = world.transport.last_packet_of_type(listener, WorldAcousticsPacket)
    assert packet.upserts[0].z == 3


async def test_same_cabin_source_listener_zone_membership_is_released_once(make_world):
    world = make_world()
    listener = world.join("Rider", x=0, y=0)
    cabin = world.server.item_service.default_item(listener, "elevator")
    world.server.item_service.add_item(cabin)
    listener.elevator_id = cabin.id
    packet = initialize(world, listener)
    assert packet.upserts[0].barriers == []
    listener.z = 1
    await world.server.delivery.broadcast(client_position_packet(listener))
    await world.server.delivery.broadcast(
        ItemRemovePacket(type="item_remove", itemId=cabin.id)
    )
    assert not world.server.world_acoustics.zone_paths


def test_discovered_package_adds_audio_anchor_without_catalogue_type_branch(
    make_world, tmp_path, monkeypatch
):
    from app.items import registry
    from app.item_catalog import ITEM_DEFINITIONS

    package = tmp_path / "custom_audio_fixture"
    plugin = package / "bell"
    plugin.mkdir(parents=True)
    (package / "__init__.py").write_text("")
    (plugin / "__init__.py").write_text("")
    (plugin / "plugin.py").write_text("""
from app.items.registry import ITEM_MODULES
from app.world_audio_sources import WorldAudioSource, item_source_id
from app.spatial_volumes import Bounds
def audio_sources(item, radius):
    return (WorldAudioSource(item_source_id(item.id, "bell"), item.id,
        Bounds(item.x,item.y,item.z,item.x,item.y,item.z), radius),)
ITEM_TYPE_PLUGIN = {"type":"bell", "order":1, "module":ITEM_MODULES["radio_station"], "audio_sources":audio_sources}
""")
    monkeypatch.syspath_prepend(str(tmp_path))
    discovered = registry._load_item_type_plugins(package, "custom_audio_fixture")
    assert len(discovered) == 1
    assert discovered[0].audio_sources is not None
    monkeypatch.setitem(
        registry.ITEM_AUDIO_SOURCE_PROVIDERS, "bell", discovered[0].audio_sources
    )
    monkeypatch.setitem(ITEM_DEFINITIONS, "bell", ITEM_DEFINITIONS["radio_station"])
    world = make_world()
    listener = world.join("Listener", x=0, y=0)
    item = world.server.item_service.default_item(listener, "radio_station")
    item.type = "bell"
    world.server.item_service.add_item(item)
    packet = initialize(world, listener)
    assert [source.id for source in packet.upserts] == [f"item:{item.id}:bell"]


async def test_normal_elevator_use_projects_opening_phase_and_targeted_boarding(
    make_world, monkeypatch
):
    world = make_world()
    rider = world.join("Rider", x=10, y=10)
    observer = world.join("Observer", x=12, y=10)
    car = world.server.item_service.default_item(rider, "elevator")
    world.server.item_service.add_item(car)
    initialize(world, rider)
    initialize(world, observer)
    runtime = world.server.item_runtime.runtimes["elevator"]
    monkeypatch.setattr(runtime, "_restart_task", lambda _identity: None)
    request = json.dumps({"type": "item_use", "itemId": car.id})
    await world.server._handle_message(rider, request)
    packet = world.transport.last_packet_of_type(observer, WorldAcousticsPacket)
    assert packet.upserts[0].barriers[0].phase.state == "opening"
    phase_upsert = next(
        index
        for index, value in enumerate(world.transport.packets_to(observer))
        if isinstance(value, ItemUpsertPacket)
    )
    acoustic = next(
        index
        for index, value in enumerate(world.transport.packets_to(observer))
        if isinstance(value, WorldAcousticsPacket)
    )
    assert phase_upsert < acoustic
    car.params.update(state="door_open", doorOpen=True)
    await world.server._handle_message(rider, request)
    assert rider.elevator_id == car.id
    from app.models import ItemElevatorStatusPacket

    status = world.transport.last_packet_of_type(rider, ItemElevatorStatusPacket)
    assert status.event == "entered"
    assert (
        world.server.world_acoustics.entries[rider.id][
            f"item:{car.id}:cabin"
        ].plan.barriers
        == ()
    )
