"""World source projections retain the acoustic evaluator's authoritative decisions."""

import json
from pathlib import Path

import pytest

from app.models import (
    ItemUpsertPacket,
    WorldAcousticsPacket,
    WorldSoundPacket,
    WallStructure,
)


def test_all_geometry_cases_project_items_like_equivalent_microphones(make_world):
    cases = json.loads(
        (
            Path(__file__).parents[2] / "client/src/state/fixtures/acousticPaths.json"
        ).read_text()
    )
    for case in cases:
        world = make_world()
        server = world.server
        listener = world.join("Listener", x=0, y=0, z=0)
        server.items.clear()
        for raw in case["structures"]:
            server.structure_service._insert(WallStructure.model_validate(raw))
        item = server.item_service.default_item(listener, "dice")
        listener.x, listener.y, listener.z = (
            case["listener"][axis] for axis in ("x", "y", "z")
        )
        item.id = "source"
        item.x, item.y, item.z = (case["source"][axis] for axis in ("x", "y", "z"))
        server.items[item.id] = item
        packet = server.world_acoustics.snapshot(listener, object())
        source = next(source for source in packet.sources if source.id == "item:source")
        assert {"gain": source.gain, "lowpassHz": source.lowpassHz} == case[
            "expected"
        ], case["name"]
        assert (
            WorldAcousticsPacket.model_validate_json(packet.model_dump_json()) == packet
        )


@pytest.mark.asyncio
async def test_recipient_transforms_do_not_mutate_shared_sound_and_work_without_livekit(
    world,
):
    left = world.join("Left", x=0, y=0)
    right = world.join("Right", x=4, y=0)
    packet = WorldSoundPacket(
        type="world_sound",
        sound="/sounds/wall.ogg",
        x=2,
        y=0,
        z=0,
        acousticZoneId="floor:0",
    )
    await world.server.delivery.broadcast(packet)
    assert packet.acousticPlan is None
    for client in (left, right):
        sent = world.transport.last_packet_of_type(client, WorldSoundPacket)
        assert sent.acousticPlan is not None
        assert sent.acousticPlan.gain == 1


def test_projection_deduplicates_then_updates_and_forgets_recipient(world):
    listener = world.join("Listener", x=0, y=0)
    item = world.server.item_service.default_item(listener, "dice")
    world.server.items[item.id] = item
    event = ItemUpsertPacket(type="item_upsert", item=item)
    service = world.server.world_acoustics
    assert service.project(listener, event) is not None
    assert service.project(listener, event) is None
    item.x += 1
    assert service.project(listener, object()) is not None
    service.forget(listener.id)
    assert service.project(listener, event) is not None


def test_browser_fixture_is_actual_server_serialization():
    from app.models import WorldAcousticSource

    packet = WorldAcousticsPacket(
        sources=[
            WorldAcousticSource(
                id="item:source",
                x=2,
                y=0,
                z=0,
                acousticZoneId="floor:0",
                gain=0.5,
                lowpassHz=2200,
                barriers=[],
                sourceEnvironmentId="platform:room",
                listenerEnvironmentId=None,
            )
        ]
    )
    fixture = (
        Path(__file__).parents[2] / "client/src/state/fixtures/worldAcoustics.json"
    )
    assert json.loads(packet.model_dump_json()) == json.loads(fixture.read_text())


@pytest.mark.asyncio
async def test_active_transients_refresh_after_wall_changes_and_are_bounded(world):
    listener = world.join("Listener", x=0, y=0)
    service = world.server.world_acoustics
    sound = WorldSoundPacket(
        type="world_sound",
        sound="/sounds/wall.ogg",
        x=2,
        y=0,
        z=0,
        acousticZoneId="floor:0",
    )
    transformed = service.transform(listener, sound)
    world.server.structure_service._insert(
        WallStructure(
            id="wall",
            floorZ=0,
            startX=1,
            startY=0,
            orientation="vertical",
            length=3,
            soundTransmission=0,
        )
    )
    updated = service.snapshot(listener, object())
    projected = next(
        source
        for source in updated.sources
        if source.id == transformed.acousticPlan.sourceId
    )
    assert projected.gain == 0
    for x in range(130):
        service.transform(listener, sound.model_copy(update={"x": x}))
    assert len(service._transients[listener.id]) == 128
    service.forget(listener.id)
    assert listener.id not in service._transients


def test_far_sources_do_not_trace_and_unchanged_paths_are_reused(world, monkeypatch):
    from app.acoustics import AcousticEvaluator
    from app.acoustic_zones import client_position_packet

    listener = world.join("Listener", x=0, y=0)
    service = world.server.world_acoustics
    original = AcousticEvaluator.plan
    traces = []

    def trace(self, source, target):
        traces.append((source, target))
        return original(self, source, target)

    monkeypatch.setattr(AcousticEvaluator, "plan", trace)
    for index in range(100):
        item = world.server.item_service.default_item(listener, "dice")
        item.id = f"far-{index}"
        item.x = 1000 + index
        world.server.items[item.id] = item
    service.snapshot(listener, client_position_packet(listener))
    first = len(traces)
    service.snapshot(listener, client_position_packet(listener))
    assert len(traces) == first
    assert first < 10


@pytest.mark.parametrize("orientation", ["horizontal", "vertical"])
def test_door_sound_projects_on_listener_side_of_opaque_wall(world, orientation):
    listener = world.join("Listener", x=4, y=5)
    server = world.server
    wall = WallStructure(
        id="wall",
        floorZ=0,
        startX=4,
        startY=5,
        orientation=orientation,
        length=1,
        soundTransmission=0,
    )
    server.structure_service._insert(wall)
    sound = WorldSoundPacket(
        type="world_sound",
        sound="/sounds/door_close.ogg",
        x=4,
        y=5,
        z=0,
        acousticZoneId="floor:0",
        doorOrientation=orientation,
    )
    for x, y in ((4, 5), (4, 4) if orientation == "horizontal" else (3, 5)):
        listener.x, listener.y = x, y
        assert server.world_acoustics.transform(listener, sound).acousticPlan.gain == 1


@pytest.mark.asyncio
async def test_departure_immediately_removes_peer_from_remaining_listener_plans(world):
    from app.acoustic_zones import client_position_packet

    listener = world.join("Listener")
    departing = world.join("Departing", x=2, y=0)
    await world.server.delivery.broadcast(client_position_packet(departing))
    before = world.transport.last_packet_of_type(listener, WorldAcousticsPacket)
    assert any(source.id == "peer:" + departing.id for source in before.sources)
    await world.server._disconnect_client(departing)
    after = world.transport.last_packet_of_type(listener, WorldAcousticsPacket)
    assert all(source.id != "peer:" + departing.id for source in after.sources)
