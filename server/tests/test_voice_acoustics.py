"""Voice paths refresh from accepted world events and share browser projection cases."""

import json
from pathlib import Path

import pytest

from app.acoustic_zones import client_position_packet
from app.items.types.elevator.runtime import set_elevator_membership
from app.models import (
    ItemRemovePacket,
    ItemUpsertPacket,
    ElevatorAcousticPhase,
    StructureRemovePacket,
    VoiceAcousticsPacket,
    WallDoor,
    WorldRestoredPacket,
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
    return world.server.voice_acoustics.snapshot(listener)


async def publish(world, actor):
    await world.server.delivery.broadcast(client_position_packet(actor))


def latest(world, listener):
    return world.transport.last_packet_of_type(listener, VoiceAcousticsPacket)


async def test_long_traversal_releases_distant_paths_and_both_forwarding_grants(
    make_world, monkeypatch
):
    world = make_world(
        grid_size=1200,
        hearing_radius=10,
        livekit_url="wss://voice.example.test",
        livekit_api_key="test-key",
        livekit_api_secret="test-secret-of-sufficient-length",
    )
    mover = world.join("Traveler", x=0, y=0)
    neighbors = [world.join(f"Neighbor {i}", x=25 + i * 30, y=0) for i in range(32)]
    await publish(world, mover)
    service = world.server.voice_acoustics

    class NoFullPathScan(dict):
        def __iter__(self):
            pytest.fail("Movement scanned cached paths for unrelated peers")

        items = keys = values = __iter__

    monkeypatch.setattr(service, "_paths", NoFullPathScan(service._paths))
    prior = None
    for neighbor in neighbors:
        mover.x, mover.y = neighbor.x + 7, 7
        await publish(world, mover)
        assert latest(world, mover).allowedListenerIds == [neighbor.id]
        assert latest(world, neighbor).allowedListenerIds == [mover.id]
        if prior:
            assert latest(world, prior).allowedListenerIds == []
        assert len(service._paths) <= 2
        assert (
            service._paths[mover.id][neighbor.id]
            is service._paths[neighbor.id][mover.id]
        )
        prior = neighbor

    # Stay inside the candidate cube while leaving the spherical hearing range.
    mover.x += 1
    mover.y += 1
    await publish(world, mover)
    assert latest(world, mover).allowedListenerIds == []
    assert latest(world, neighbors[-1]).allowedListenerIds == []
    assert not service._paths


async def test_disconnect_retires_only_departing_voice_links(voice_world):
    world, listener, source = voice_world
    staying = world.join("Staying", x=4, y=0)
    await publish(world, listener)
    service = world.server.voice_acoustics
    stable = service._paths[listener.id][staying.id]

    await world.server._disconnect_client(source)

    assert source.id not in service._paths
    assert service._paths[listener.id] == {staying.id: stable}
    assert service._paths[staying.id][listener.id] is stable
    assert latest(world, listener).allowedListenerIds == [staying.id]
    assert latest(world, staying).allowedListenerIds == [listener.id]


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
    cabin.params.update(state="moving", targetZ=40)
    world.server.item_service.add_item(cabin)
    set_elevator_membership(listener, cabin.id)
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
    set_elevator_membership(listener, cabin.id)
    phase = ElevatorAcousticPhase(
        id=1000, state="closing", elapsedMs=0, durationMs=1000
    )
    monkeypatch.setattr(world.server.item_runtime, "acoustic_phase", lambda item: phase)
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
    set_elevator_membership(source, cabin.id)
    await publish(world, source)
    assert latest(world, listener).sources[0].barriers == []
    set_elevator_membership(listener, "missing")
    await publish(world, listener)
    assert latest(world, listener).sources == []


def test_hearing_candidate_queries_are_local_and_do_not_rescan_roster(
    voice_world, monkeypatch
):
    world, listener, source = voice_world
    for identity in range(1000):
        world.join(
            f"Far{identity}",
            client_id=f"far-{identity}",
            x=1000 + identity * 100,
            y=0,
            permissions={"voice.send"},
        )
    service = world.server.voice_acoustics
    assert [entry.id for entry in service.snapshot(listener).sources] == [source.id]

    class CountingRoster(dict):
        scans = 0

        def values(self):
            self.scans += 1
            return super().values()

    roster = CountingRoster(world.server.clients)
    world.server.clients = roster
    active_checks = []
    original = service._active
    monkeypatch.setattr(
        service, "_active", lambda peer: active_checks.append(peer.id) or original(peer)
    )
    source.x = 3
    world.server._prepare_audio_projection(client_position_packet(source))
    projected = service.snapshot(listener)
    assert [entry.id for entry in projected.sources] == [source.id]
    assert roster.scans == 0
    assert len(active_checks) <= 2
    arriving = service._peers["far-999"]
    arriving.x = 4
    world.server._prepare_audio_projection(client_position_packet(arriving))
    projected = service.snapshot(listener)
    assert {entry.id for entry in projected.sources} == {source.id, arriving.id}
    assert roster.scans == 0


def test_unchanged_projection_does_not_serialize_a_complete_snapshot(
    voice_world, monkeypatch
):
    world, listener, source = voice_world
    service = world.server.voice_acoustics
    assert service.project(listener, client_position_packet(source)) is not None
    monkeypatch.setattr(
        VoiceAcousticsPacket,
        "model_dump",
        lambda *_args, **_kwargs: pytest.fail("Unchanged snapshot was serialized."),
    )
    assert service.project(listener, client_position_packet(source)) is None


def test_hearing_index_rebuilds_once_when_world_radius_changes(voice_world):
    world, listener, source = voice_world
    source.x = 30
    service = world.server.voice_acoustics
    assert not service.snapshot(listener).sources
    world.server.hearing_radius = 40
    assert [entry.id for entry in service.snapshot(listener).sources] == [source.id]
