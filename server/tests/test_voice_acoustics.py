"""Voice paths refresh from accepted world events and share browser projection cases."""

import json
from pathlib import Path

import pytest

from app.acoustic_zones import client_position_packet
from app.acoustic_environments import environment_id
from app.acoustics import AcousticPoint
from app.models import (
    ItemRemovePacket,
    ItemUpsertPacket,
    ElevatorAcousticPhase,
    StructureRemovePacket,
    VoiceAcousticsPacket,
    WallDoor,
    WorldRestoredPacket,
    Platform,
    EffectStage,
)


PRESETS = {
    "solid": {"title": "Solid", "movementBlocked": True, "soundTransmission": 0},
    "curtain": {
        "title": "Curtain",
        "movementBlocked": False,
        "soundTransmission": 0.4,
        "occlusionLowpassHz": 1800,
    },
}


@pytest.fixture
def voice_world(make_world):
    world = make_world(
        structure_presets=PRESETS,
        livekit_url="wss://voice.example.test",
        livekit_api_key="test-key",
        livekit_api_secret="test-secret",
    )
    listener = world.join("Listener", client_id="listener", x=0, y=0)
    source = world.join("Source", client_id="source", x=2, y=0)
    return world, listener, source


def snapshot(world, listener):
    return world.server.voice_acoustics.snapshot(listener, object())


async def publish(world, actor):
    await world.server.delivery.broadcast(client_position_packet(actor))


def latest(world, listener):
    return world.transport.last_packet_of_type(listener, VoiceAcousticsPacket)


def test_voice_environment_ids_follow_source_and_listener_membership(voice_world):
    world, listener, source = voice_world
    for identity, x, effect in (
        ("source-space", source.x, "echo"),
        ("listener-space", listener.x, "reverb"),
    ):
        world.server.platform_service.platforms[identity] = Platform(
            id=identity,
            name=identity,
            startX=x,
            endX=x,
            startY=0,
            endY=0,
            z=0,
            effects=[EffectStage(effect=effect)],
        )
    plan = snapshot(world, listener).sources[0]
    assert plan.id == source.id
    assert plan.sourceEnvironmentId == "platform:source-space"
    assert plan.listenerEnvironmentId == "platform:listener-space"
    source.x = 3
    moved = snapshot(world, listener).sources[0]
    assert moved.sourceEnvironmentId is None
    assert moved.listenerEnvironmentId == "platform:listener-space"


@pytest.mark.parametrize("kind", ["platform", "region"])
async def test_environment_edits_refresh_voice_selection_without_movement(
    voice_world, kind
):
    from app.models import (
        NamedRegion,
        PlatformUpsertPacket,
        PlatformRemovePacket,
        RegionUpsertPacket,
        RegionRemovePacket,
    )

    world, listener, source = voice_world
    await publish(world, source)
    values = dict(
        id="room",
        name="Room",
        startX=source.x,
        endX=source.x,
        startY=source.y,
        endY=source.y,
        effects=[EffectStage(effect="echo")],
    )
    if kind == "platform":
        space = Platform(z=source.z, **values)
        world.server.platform_service.platforms[space.id] = space
        await world.server.delivery.broadcast(
            PlatformUpsertPacket(type="platform_upsert", platform=space)
        )
    else:
        space = NamedRegion(floorZ=source.z, **values)
        world.server.region_service.regions[space.id] = space
        await world.server.delivery.broadcast(
            RegionUpsertPacket(type="region_upsert", region=space)
        )
    assert latest(world, listener).sources[0].sourceEnvironmentId == f"{kind}:room"
    if kind == "platform":
        world.server.platform_service.platforms.pop("room")
        await world.server.delivery.broadcast(
            PlatformRemovePacket(type="platform_remove", platformId="room")
        )
    else:
        world.server.region_service.regions.pop("room")
        await world.server.delivery.broadcast(
            RegionRemovePacket(type="region_remove", regionId="room")
        )
    assert latest(world, listener).sources[0].sourceEnvironmentId is None


def test_environment_membership_boundaries_overlap_and_cabins(voice_world):
    world, _, _ = voice_world
    platforms = world.server.platform_service.platforms
    for identity, priority in (("b", 0), ("a", 0), ("priority", 1)):
        platforms[identity] = Platform(
            id=identity,
            name=identity,
            startX=0,
            endX=2,
            startY=0,
            endY=2,
            z=0,
            effects=[EffectStage(effect="echo")],
            environmentPriority=priority,
        )
    point = AcousticPoint(2, 2, 0, "floor:0")
    assert environment_id(world.server, point) == "platform:priority"
    del platforms["priority"]
    assert environment_id(world.server, point) == "platform:a"
    assert environment_id(world.server, AcousticPoint(2.01, 2, 0, "floor:0")) is None
    assert environment_id(world.server, AcousticPoint(2, 2, 1, "floor:1")) is None
    assert environment_id(world.server, AcousticPoint(2, 2, 0, "elevator:car")) is None


async def test_wall_door_and_removal_reconcile_both_subscription_directions(
    voice_world,
):
    world, listener, source = voice_world
    wall = world.server.structure_service.add_wall(
        listener, preset_id="solid", direction="east"
    )
    await world.server._publish_door_wall(wall)
    assert latest(world, listener).sources == []
    assert latest(world, listener).allowedListenerIds == []
    assert latest(world, source).sources == []

    door = WallDoor(id="door", title="Door", offset=0, isOpen=True)
    wall.doors.append(door)
    await world.server._publish_door_wall(wall)
    assert [entry.id for entry in latest(world, listener).sources] == ["source"]
    assert latest(world, listener).allowedListenerIds == ["source"]
    door.isOpen = False
    await world.server._publish_door_wall(wall)
    assert latest(world, listener).sources == []
    world.server.structure_service.structures.pop(wall.id)
    await world.server.delivery.broadcast(
        StructureRemovePacket(type="structure_remove", structureId=wall.id)
    )
    assert [entry.id for entry in latest(world, listener).sources] == ["source"]


def test_partial_transmission_projection_matches_browser_fixture(voice_world):
    world, listener, _source = voice_world
    world.server.structure_service.add_wall(
        listener, preset_id="curtain", direction="east"
    )
    projected = snapshot(world, listener)
    fixture = json.loads(
        (
            Path(__file__).parents[2] / "client/src/state/fixtures/voiceAcoustics.json"
        ).read_text()
    )
    assert projected.model_dump(exclude_none=True) == fixture["curtain"]


async def test_admission_sends_first_snapshot_then_refreshes_both_voice_peers(
    voice_world,
):
    world, listener, existing_source = voice_world
    server = world.server
    existing_source.revoked = True
    server.clients.pop(existing_source.websocket, None)
    server.authenticated_clients.pop(existing_source.websocket, None)
    source = world.connect("Arriving", client_id="arriving", x=2, y=0)
    source.authenticated = True
    source.user_id = "arriving-user"
    source.role = "admin"
    source.permissions = server.auth_service.list_all_permissions()

    welcome = server._activate_authenticated_client(source)
    assert welcome is not None and not source.world_ready
    source.x, source.y, source.z = listener.x + 2, listener.y, listener.z
    source.permissions = {"voice.send"}
    assert world.transport.packets_of_type(listener, VoiceAcousticsPacket) == []

    assert await server.delivery.admit(source, welcome)
    admitted_snapshot = latest(world, source)
    assert [entry.id for entry in admitted_snapshot.sources] == [listener.id]
    assert world.transport.packets_of_type(listener, VoiceAcousticsPacket) == []

    await server.delivery.broadcast(client_position_packet(source))
    assert [entry.id for entry in latest(world, listener).sources] == [source.id]
    assert [entry.id for entry in latest(world, source).sources] == [listener.id]


async def test_movement_cross_elevation_range_and_leaving_refresh_candidates(
    voice_world,
):
    world, listener, source = voice_world
    world.server.structure_service.add_wall(
        listener, preset_id="solid", direction="east"
    )
    await publish(world, source)
    assert latest(world, listener).sources == []
    source.z = 1
    await publish(world, source)
    assert [entry.id for entry in latest(world, listener).sources] == ["source"]
    source.z = int(world.server.hearing_radius) + 1
    await publish(world, source)
    assert latest(world, listener).sources == []
    source.z = 1
    await publish(world, source)
    await world.server._disconnect_client(source)
    assert latest(world, listener).sources == []
    assert latest(world, listener).allowedListenerIds == []


async def test_world_restore_invalidates_previously_cached_wall_paths(voice_world):
    world, listener, source = voice_world
    await publish(world, source)
    assert latest(world, listener).sources
    world.server.structure_service.add_wall(
        listener, preset_id="solid", direction="east"
    )
    await world.server.delivery.broadcast(
        WorldRestoredPacket(
            type="world_restored", items=[], structures=[], regions=[], ambiances=[]
        )
    )
    assert latest(world, listener).sources == []


async def test_publication_permission_is_applied_in_each_direction(voice_world):
    world, listener, source = voice_world
    source.permissions.discard("voice.send")
    await publish(world, source)
    assert latest(world, listener).sources == []
    assert latest(world, listener).allowedListenerIds == ["source"]
    assert [entry.id for entry in latest(world, source).sources] == ["listener"]
    assert latest(world, source).allowedListenerIds == []


async def test_movement_reuses_paths_that_do_not_touch_the_moved_identity(
    voice_world, monkeypatch
):
    world, listener, source = voice_world
    third = world.join("Third", client_id="third", x=3, y=0)
    await publish(world, source)
    evaluator = world.server.voice_acoustics._evaluator
    calls = []
    original = evaluator.plan

    def counted(first, second):
        calls.append((first.x, second.x))
        return original(first, second)

    monkeypatch.setattr(evaluator, "plan", counted)
    listener.x = -1
    await publish(world, listener)
    assert len(calls) == 2
    assert latest(world, third).sources


async def test_non_acoustic_item_removal_does_not_emit_unchanged_paths(voice_world):
    world, listener, source = voice_world
    await publish(world, source)
    world.transport.clear()
    await world.server.delivery.broadcast(
        ItemRemovePacket(type="item_remove", itemId="missing")
    )
    assert world.transport.packets_of_type(listener, VoiceAcousticsPacket) == []


async def test_permission_refresh_updates_other_listeners_without_retracing_world(
    voice_world, monkeypatch
):
    world, listener, source = voice_world
    await publish(world, source)
    evaluator = world.server.voice_acoustics._evaluator
    plan = monkeypatch.spy(evaluator, "plan") if hasattr(monkeypatch, "spy") else None
    monkeypatch.setattr(
        evaluator, "plan", lambda *points: pytest.fail("Unchanged paths were retraced.")
    )
    # The joined fixture identity has no durable account, so refreshing removes its grants.
    await world.server._send_auth_permissions(source)
    assert latest(world, listener).sources == []
    assert plan is None


async def test_removing_a_cabin_updates_every_recipient(voice_world):
    world, listener, source = voice_world
    cabin = world.server.item_service.default_item(listener, "elevator")
    cabin.params["state"] = "moving"
    world.server.item_service.add_item(cabin)
    listener.elevator_id = cabin.id
    await world.server.delivery.broadcast(
        ItemUpsertPacket(type="item_upsert", item=cabin)
    )
    assert latest(world, listener).sources and latest(world, source).sources
    world.server.item_service.remove_item(cabin.id)
    await world.server.delivery.broadcast(
        ItemRemovePacket(type="item_remove", itemId=cabin.id)
    )
    assert latest(world, listener).sources == []
    assert latest(world, source).sources == []


async def test_cabin_timelines_survive_movement_and_same_cabin_has_no_barrier(
    voice_world, monkeypatch
):
    world, listener, source = voice_world
    now = [1000]
    monkeypatch.setattr(world.server.item_service, "now_ms", lambda: now[0])
    cabin = world.server.item_service.default_item(listener, "elevator")
    cabin.params["state"] = "closing"
    world.server.item_service.add_item(cabin)
    listener.elevator_id = cabin.id
    phase = ElevatorAcousticPhase(
        id=1000, state="closing", elapsedMs=0, durationMs=1000
    )
    monkeypatch.setattr(
        world.server.item_runtime.elevator, "acoustic_phase", lambda item: phase
    )
    await world.server.delivery.broadcast(
        ItemUpsertPacket(type="item_upsert", item=cabin)
    )
    initial = latest(world, listener).sources[0]
    assert initial.id == source.id and initial.gain == 1
    assert initial.barriers[0].soundTransmission == 0.25
    assert initial.barriers[0].phase.elapsedMs == 0
    now[0] = 1500
    source.x = 3
    await publish(world, source)
    # Position events do not republish an unchanged path just to advance its clock.
    assert latest(world, listener).sources[0].barriers[0].phase.elapsedMs == 0
    source.elevator_id = cabin.id
    await publish(world, source)
    assert latest(world, listener).sources[0].barriers == []
    listener.elevator_id = "missing"
    await publish(world, listener)
    assert latest(world, listener).sources == []
