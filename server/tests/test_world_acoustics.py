"""Continuous acoustic deltas retain blocked paths and scale with affected links."""

from app.acoustic_zones import client_position_packet
from app.items.types.elevator.runtime import set_elevator_membership
from app.models import (
    BroadcastPositionPacket,
    ElevatorPositionPacket,
    ItemElevatorStatusPacket,
    ItemRemovePacket,
    ItemUpsertPacket,
    StructureRemovePacket,
    WorldAcousticsPacket,
    StructureUpsertPacket,
    UserLeftPacket,
    WorldRestoredPacket,
    WorldAcousticSource,
    VoiceAcousticsPacket,
    WorldSoundInterestResultPacket,
    WorldSoundPacket,
    ElevatorAcousticPhase,
)
from app.world_audio_sources import (
    item_source_id,
    ambiance_source_id,
    travelator_source_id,
    sound_source_id,
)
import json
import asyncio
from importlib import import_module
from pathlib import Path
import sys


def emitter(world, actor, *, x=2, y=0):
    item = world.server.item_service.default_item(actor, "radio_station")
    item.x, item.y = x, y
    item.params["emitSound"] = "/sounds/test.ogg"
    world.server.item_service.add_item(item)
    return item


def initialize(world, listener):
    return world.server.world_acoustics.project(listener, object())


async def test_cabin_travel_replaces_shared_source_once_for_multiple_riders(
    make_world, monkeypatch
):
    world = make_world(
        livekit_url="wss://voice.example.test",
        livekit_api_key="test-key",
        livekit_api_secret="test-secret-of-sufficient-length",
    )
    server = world.server
    outside = world.join("Outside", x=1, y=0)
    riders = [world.join(f"Rider {i}", x=2, y=0) for i in range(3)]
    cabin = server.item_service.default_item(riders[0], "elevator")
    cabin.x, cabin.y = 2, 0
    cabin.params.update(currentZ=0, targetZ=40, state="moving")
    server.item_service.add_item(cabin)
    for rider in riders:
        set_elevator_membership(rider, cabin.id)
    for recipient in (outside, *riders):
        await server._send_welcome(recipient)
    voice_before = {
        rider.id: len(world.transport.packets_of_type(rider, VoiceAcousticsPacket))
        for rider in riders
    }

    catalog = server.world_acoustics.catalog
    replace = catalog.replace
    heights = []

    def replace_cabin(owner, sources):
        if owner == f"item:{cabin.id}":
            heights.append(sources[0].bounds.min_z)
        return replace(owner, sources)

    monkeypatch.setattr(catalog, "replace", replace_cabin)
    runtime = server.item_runtime.runtimes["elevator"]
    await runtime._broadcast_travel_position(cabin, 3)

    assert heights == [3]
    for rider in riders:
        packets = world.transport.packets_to(rider)
        height, status = (
            next(i for i, packet in enumerate(packets) if isinstance(packet, kind))
            for kind in (ElevatorPositionPacket, ItemElevatorStatusPacket)
        )
        assert height < status
        assert rider.z == packets[status].z == 3
        assert (
            len(world.transport.packets_of_type(rider, VoiceAcousticsPacket))
            == voice_before[rider.id]
        )
        voice = world.transport.last_packet_of_type(rider, VoiceAcousticsPacket)
        assert set(voice.allowedListenerIds) == {
            outside.id,
            *(peer.id for peer in riders if peer is not rider),
        }
        assert all(
            not entry.barriers for entry in voice.sources if entry.id != outside.id
        )


async def test_arrival_publishes_open_door_before_targeted_status_and_exit(
    make_world, monkeypatch
):
    world = make_world(
        livekit_url="wss://voice.example.test",
        livekit_api_key="test-key",
        livekit_api_secret="test-secret-of-sufficient-length",
    )
    server = world.server
    outside = world.join("Outside", x=1, y=0)
    riders = [world.join(f"Rider {i}", x=2, y=0) for i in range(2)]
    cabin = server.item_service.default_item(riders[0], "elevator")
    cabin.x, cabin.y = 2, 0
    cabin.params.update(currentZ=0, state="arriving", doorOpen=False)
    server.item_service.add_item(cabin)
    runtime = server.item_runtime.runtimes["elevator"]
    runtime._begin_phase(cabin, "arriving", 1)
    for rider in riders:
        set_elevator_membership(rider, cabin.id)
    for recipient in (outside, *riders):
        await server._send_welcome(recipient)
    world.transport.clear()

    opened = asyncio.Event()
    status_waiting = asyncio.Event()
    release_status = asyncio.Event()
    exit_at_observer = asyncio.Event()
    first, second = riders
    record = world.transport.deliver

    async def delayed_arrival(recipient, packet):
        if (
            recipient is first
            and isinstance(packet, ItemElevatorStatusPacket)
            and packet.event == "arrived"
        ):
            status_waiting.set()
            await release_status.wait()
        delivered = await record(recipient, packet)
        if (
            recipient is outside
            and isinstance(packet, BroadcastPositionPacket)
            and packet.id == first.id
            and packet.acousticZoneId == "floor:0"
        ):
            exit_at_observer.set()
        return delivered

    async def advance_opening(_seconds):
        if cabin.params["state"] == "door_open":
            opened.set()
            await asyncio.Event().wait()

    monkeypatch.setattr(runtime._work, "sleep", advance_opening)
    monkeypatch.setattr(world.transport, "deliver", delayed_arrival)
    job = asyncio.create_task(runtime.run_cycle(cabin.id))
    exiting = None
    try:
        await asyncio.wait_for(status_waiting.wait(), 2)
        zone = f"elevator:{cabin.id}"
        assert server.world_acoustics.catalog.enclosures[zone].enclosure.is_open
        exiting = asyncio.create_task(runtime.use(first, cabin))
        await asyncio.wait_for(exit_at_observer.wait(), 2)
        assert first.acoustic_enclosure_zone_id is None
        assert second.acoustic_enclosure_zone_id == zone
        release_status.set()
        await asyncio.wait_for(exiting, 2)
        await asyncio.wait_for(opened.wait(), 2)
        for rider in riders:
            packets = world.transport.packets_to(rider)
            open_item = next(
                i
                for i, packet in enumerate(packets)
                if isinstance(packet, ItemUpsertPacket)
                and packet.item.params["state"] == "door_open"
            )
            status = next(
                i
                for i, packet in enumerate(packets)
                if isinstance(packet, ItemElevatorStatusPacket)
                and packet.event == "arrived"
            )
            assert open_item < status
        assert [
            packet.event
            for packet in world.transport.packets_of_type(
                first, ItemElevatorStatusPacket
            )
        ] == ["arrived", "exited"]
        voice = world.transport.last_packet_of_type(first, VoiceAcousticsPacket)
        assert set(voice.allowedListenerIds) == {outside.id, second.id}
        sources = {source.id: source for source in voice.sources}
        assert sources[outside.id].barriers == []
        assert sources[second.id].barriers[0].strength == 0
    finally:
        release_status.set()
        if exiting is not None and not exiting.done():
            exiting.cancel()
            await asyncio.gather(exiting, return_exceptions=True)
        job.cancel()
        await job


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
    moved = client_position_packet(listener)
    world.server.world_acoustics.commit(moved)
    assert world.server.world_acoustics.project(listener, moved) is None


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
    cabin.params.update(state="moving", targetZ=4)
    elevator = world.server.item_runtime.runtimes["elevator"]
    await elevator._broadcast_travel_position(cabin, 3)
    packet = world.transport.last_packet_of_type(listener, WorldAcousticsPacket)
    assert packet.upserts[0].z == 3


async def test_same_cabin_source_listener_zone_membership_is_released_once(make_world):
    world = make_world()
    listener = world.join("Rider", x=0, y=0)
    cabin = world.server.item_service.default_item(listener, "elevator")
    world.server.item_service.add_item(cabin)
    set_elevator_membership(listener, cabin.id)
    packet = initialize(world, listener)
    assert packet.upserts[0].barriers == []
    listener.z = 1
    await world.server.delivery.broadcast(client_position_packet(listener))
    world.server.item_service.remove_item(cabin.id)
    await world.server.delivery.broadcast(
        ItemRemovePacket(type="item_remove", itemId=cabin.id)
    )
    assert not world.server.world_acoustics.zone_paths


async def test_discovered_package_owns_enclosure_paths_and_playback(
    make_world, tmp_path, monkeypatch
):
    from app.items import registry
    from app.item_catalog import ITEM_DEFINITIONS
    from app.item_type_handlers import ITEM_TYPE_HANDLERS

    package = tmp_path / "custom_audio_fixture"
    plugin = package / "studio"
    plugin.mkdir(parents=True)
    (package / "__init__.py").write_text("")
    (plugin / "__init__.py").write_text("")
    (plugin / "plugin.py").write_text("""
from app.acoustics import AcousticEnclosure
from app.items.registry import ITEM_MODULES
from app.world_audio_sources import WorldAudioSource, item_source_id
from app.spatial_volumes import Bounds
def audio_sources(item, radius):
    state = item.params.get("panel")
    return (WorldAudioSource(item_source_id(item.id, "room"), item.id,
        Bounds(item.x,item.y,item.z,item.x,item.y,item.z), radius, zone_id=item.params["zone"],
        enclosure=AcousticEnclosure(0, 1200, is_open=state == "open",
            phase_state="opening" if state == "opening" else None)),)
ITEM_TYPE_PLUGIN = {"type":"studio", "order":1, "module":ITEM_MODULES["widget"],
    "audio_sources":audio_sources, "runtime_factory":"create_runtime"}
""")
    (plugin / "runtime.py").write_text("""
from app.acoustic_zones import client_position_packet
from app.items.runtime_contract import RuntimeHooks
from app.protocol_models.audio import ElevatorAcousticPhase
def create_runtime(services):
    async def shutdown():
        pass
    async def enter(client, item):
        client.acoustic_enclosure_zone_id = item.params["zone"]
        await services.delivery.broadcast(client_position_packet(client))
    def acoustic_phase(item):
        if item.params.get("panel") == "opening":
            started = item.params["started"]
            return ElevatorAcousticPhase(id=started, state="opening",
                elapsedMs=services.item_service.now_ms() - started, durationMs=1000)
    return RuntimeHooks(shutdown=shutdown, handle_use=enter, acoustic_phase=acoustic_phase)
""")
    monkeypatch.syspath_prepend(str(tmp_path))
    discovered = registry._load_item_type_plugins(package, "custom_audio_fixture")
    assert len(discovered) == 1
    assert discovered[0].audio_sources is not None
    monkeypatch.setattr(registry, "ITEM_PLUGINS", (*registry.ITEM_PLUGINS, *discovered))
    monkeypatch.setitem(
        sys.modules,
        "app.items.types.studio.runtime",
        import_module("custom_audio_fixture.studio.runtime"),
    )
    monkeypatch.setitem(
        registry.ITEM_AUDIO_SOURCE_PROVIDERS, "studio", discovered[0].audio_sources
    )
    monkeypatch.setitem(ITEM_DEFINITIONS, "studio", ITEM_DEFINITIONS["widget"])
    monkeypatch.setitem(registry.ITEM_MODULES, "studio", discovered[0].module)
    monkeypatch.setitem(ITEM_TYPE_HANDLERS, "studio", ITEM_TYPE_HANDLERS["widget"])
    world = make_world(
        livekit_url="wss://voice.example.test",
        livekit_api_key="key",
        livekit_api_secret="secret",
    )
    outside = world.join("Outside", x=0, y=0)
    inside = world.join("Inside", x=2, y=0)
    companion = world.join("Companion", x=2, y=0)
    zone = "room/use-as-an-opaque-id"
    item = world.server.item_service.default_item(inside, "widget")
    item.type = "studio"
    item.params.update(zone=zone, panel="closed")
    world.server.item_service.add_item(item)
    anchor = item_source_id(item.id, "room")
    acoustics = world.server.world_acoustics
    now = 1000
    monkeypatch.setattr(world.server.item_service, "now_ms", lambda: now)
    packet = initialize(world, outside)
    assert [source.id for source in packet.upserts] == [anchor]
    assert acoustics.entries[outside.id][anchor].plan.evaluate().gain == 0

    for occupant in (inside, companion):
        await world.server._handle_message(
            occupant, json.dumps({"type": "item_use", "itemId": item.id})
        )
        assert occupant.acoustic_enclosure_zone_id == zone
        assert acoustics.entries[occupant.id][anchor].plan.barriers == ()
    assert world.server.voice_acoustics.snapshot(outside).allowedListenerIds == []
    same_zone = world.server.voice_acoustics.snapshot(inside)
    assert [(source.id, source.barriers) for source in same_zone.sources] == [
        (companion.id, [])
    ]

    await world.server.delivery.send(
        outside,
        WorldSoundPacket(
            type="world_sound",
            sound="/sounds/test.ogg",
            x=2,
            y=0,
            z=0,
            acousticZoneId=zone,
        ),
    )
    issued = world.transport.last_packet_of_type(outside, WorldSoundPacket)
    assert issued.acousticAdmission == "accepted"
    assert issued.acousticPlan.barriers[0].soundTransmission == 0
    await world.server._handle_message(
        outside,
        json.dumps(
            dict(
                type="world_sound_interest",
                playbackId=issued.playbackId,
                action="begin",
            )
        ),
    )
    assert not world.transport.packets_of_type(outside, WorldSoundInterestResultPacket)
    private_anchor = sound_source_id(issued.playbackId)
    assert acoustics.entries[outside.id][private_anchor].plan.evaluate().gain == 0

    item.params.update(panel="opening", started=750)
    await world.server.item_runtime.broadcast_item(item)
    assert acoustics.entries[outside.id][private_anchor].plan.evaluate().gain == 0.25
    visible = world.transport.last_packet_of_type(outside, VoiceAcousticsPacket)
    assert set(visible.allowedListenerIds) == {inside.id, companion.id}
    assert visible.sources[0].barriers[0].phase.elapsedMs == 250
    now = 1200
    outside.x = 1
    moved = client_position_packet(outside)

    class NoScan(dict):
        def values(self):
            raise AssertionError("Warm acoustic projection scanned all world items")

    with monkeypatch.context() as warm:
        warm.setattr(world.server.item_service, "items", NoScan(world.server.items))
        world.server._prepare_audio_projection(moved)
        projected = world.server.voice_acoustics.snapshot(outside)
        assert projected.sources[0].barriers[0].phase.elapsedMs == 450
        world.server.world_acoustics.project(outside, moved)
        ordinary = world.server.item_service.default_item(outside, "widget")
        ordinary_event = ItemUpsertPacket(type="item_upsert", item=ordinary)
        assert world.server.voice_acoustics.project(outside, ordinary_event) is None
        ordinary_remove = ItemRemovePacket(type="item_remove", itemId=ordinary.id)
        assert world.server.voice_acoustics.project(outside, ordinary_remove) is None

    renamed = "opaque-next-room"
    item.params["zone"] = renamed
    changed = ItemUpsertPacket(type="item_upsert", item=item)
    await world.server.delivery.broadcast(changed)
    assert acoustics.changed_enclosure_zones() == {zone, renamed}
    assert acoustics.entries[outside.id][anchor].source.acoustic_zone_id == renamed
    assert acoustics.entries[outside.id][private_anchor].plan.evaluate().gain == 0
    assert (
        world.transport.last_packet_of_type(
            outside, VoiceAcousticsPacket
        ).allowedListenerIds
        == []
    )
    item.params["zone"] = zone
    await world.server.item_runtime.broadcast_item(item)
    assert set(
        world.transport.last_packet_of_type(
            outside, VoiceAcousticsPacket
        ).allowedListenerIds
    ) == {inside.id, companion.id}

    world.server.item_service.remove_item(item.id)
    removed = ItemRemovePacket(type="item_remove", itemId=item.id)
    await world.server.delivery.broadcast(removed)
    assert acoustics.changed_enclosure_zones() == {zone}
    assert anchor not in acoustics.entries[outside.id]
    assert acoustics.entries[outside.id][private_anchor].plan.evaluate().gain == 0
    assert (
        world.transport.last_packet_of_type(
            outside, VoiceAcousticsPacket
        ).allowedListenerIds
        == []
    )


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


async def test_restore_drops_teleport_preparation_and_its_route_plans(make_world):
    world = make_world()
    listener = world.join("Listener", x=0, y=0)
    destination = emitter(world, listener, x=30, y=0)
    initialize(world, listener)
    projection = world.server.world_acoustics
    prepared = projection.prepare_route(listener, (0, 0, 0), (30, 0, 0), 2000, False)
    assert prepared.preparedIds == [item_source_id(destination.id)]
    await world.server.delivery.broadcast(
        WorldRestoredPacket(
            type="world_restored",
            items=[destination],
            structures=[],
            regions=[],
            ambiances=[],
        )
    )
    reset = world.transport.last_packet_of_type(listener, WorldAcousticsPacket)
    assert reset.reset and reset.upserts == []
    assert listener.id not in projection.routes
