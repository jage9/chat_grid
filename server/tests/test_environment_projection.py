"""Configured environment identities follow real world, microphone and local event paths."""

import json
from pathlib import Path

from app.acoustic_zones import client_position_packet
from app.models import (
    EffectStage,
    NamedRegion,
    RegionUpsertPacket,
    RegionRemovePacket,
    WorldSoundPacket,
    WorldAcousticsPacket,
    VoiceAcousticsPacket,
)
from app.rectangle_editor import public_entity

FX = [EffectStage(effect="reverb", value=50, amount=50, bypass=False)]


def region(identity="room", start=0, end=5, priority=1):
    return NamedRegion(
        id=identity,
        name=identity,
        startZ=0,
        endZ=0,
        startX=start,
        startY=0,
        endX=end,
        endY=5,
        effects=FX,
        environmentPriority=priority,
    )


async def test_world_environment_edit_reuses_transmission_and_tracks_movement(
    make_world,
):
    world = make_world()
    listener = world.join("Listener", x=0, y=0)
    radio = world.server.item_service.default_item(listener, "radio_station")
    radio.x = 2
    radio.params["emitSound"] = "http://example.com/stream"
    world.server.item_service.add_item(radio)
    projection = world.server.world_acoustics
    projection.project(listener, object())
    before = projection.plan_count
    space = region()
    world.server.region_service.regions[space.id] = space
    await world.server.delivery.broadcast(
        RegionUpsertPacket(
            type="region_upsert", region=public_entity(world.server, space)
        )
    )
    packet = world.transport.last_packet_of_type(listener, WorldAcousticsPacket)
    source = next(
        source for source in packet.upserts if source.id == f"item:{radio.id}:emit"
    )
    assert source.sourceEnvironmentId == source.listenerEnvironmentId == "region:room"
    assert projection.plan_count == before
    listener.x = 8
    await world.server.delivery.broadcast(client_position_packet(listener))
    source = world.transport.last_packet_of_type(
        listener, WorldAcousticsPacket
    ).upserts[0]
    assert (
        source.sourceEnvironmentId == "region:room"
        and source.listenerEnvironmentId is None
    )
    world.server.region_service.regions.pop(space.id)
    await world.server.delivery.broadcast(
        RegionRemovePacket(type="region_remove", regionId=space.id)
    )
    source = world.transport.last_packet_of_type(
        listener, WorldAcousticsPacket
    ).upserts[0]
    assert source.sourceEnvironmentId is None


async def test_microphone_and_actor_local_feedback_receive_same_indexed_selection(
    make_world,
):
    world = make_world(
        livekit_url="wss://voice.example.test",
        livekit_api_key="test",
        livekit_api_secret="secret",
    )
    listener = world.join("Listener", x=0, y=0)
    peer = world.join("Peer", x=2, y=0)
    space = region()
    world.server.region_service.regions[space.id] = space
    await world.server.delivery.broadcast(
        RegionUpsertPacket(
            type="region_upsert", region=public_entity(world.server, space)
        )
    )
    voice = world.transport.last_packet_of_type(listener, VoiceAcousticsPacket)
    assert voice.sources[0].id == peer.id
    assert (
        voice.sources[0].sourceEnvironmentId
        == voice.sources[0].listenerEnvironmentId
        == "region:room"
    )
    await world.server.delivery.send(
        listener,
        WorldSoundPacket(
            type="world_sound",
            sound="/sounds/test.ogg",
            x=0,
            y=0,
            z=0,
            acousticZoneId="floor:0",
            actorId=listener.id,
            localFeedback=True,
        ),
    )
    event = world.transport.last_packet_of_type(listener, WorldSoundPacket)
    assert (
        event.acousticAdmission == "denied"
    )  # Local feedback needs no world-spatial lease.
    assert event.sourceEnvironmentId == event.listenerEnvironmentId == "region:room"
    assert not world.server.transient_acoustics.sessions[listener.id].pending


async def test_far_environment_edit_does_not_retrace_unrelated_world_paths(make_world):
    world = make_world()
    listener = world.join("Listener", x=0, y=0)
    radio = world.server.item_service.default_item(listener, "radio_station")
    radio.params["emitSound"] = "http://example.com/stream"
    world.server.item_service.add_item(radio)
    projection = world.server.world_acoustics
    projection.project(listener, object())
    before = projection.plan_count, projection.serialized_count
    space = region(start=10000, end=10005)
    world.server.region_service.regions[space.id] = space
    await world.server.delivery.broadcast(
        RegionUpsertPacket(type="region_upsert", region=space)
    )
    assert (projection.plan_count, projection.serialized_count) == before


def test_environment_fields_persist_restore_and_old_worlds_remain_unconfigured(
    make_world,
):
    world = make_world()
    platform = world.server.platform_service.platforms["ground"]
    assert platform.effects == [] and platform.environmentPriority == 0
    platform.effects, platform.environmentPriority = FX, 7
    state = world.server.platform_service.dump_state()
    world.server.platform_service.restore_state(state)
    restored = world.server.platform_service.platforms["ground"]
    assert restored.effects == FX and restored.environmentPriority == 7
    space = region()
    world.server.region_service.regions[space.id] = space
    state = world.server.region_service.dump_state()
    world.server.region_service.restore_state(state)
    assert world.server.region_service.regions[space.id].effects == FX


async def test_context_only_enter_leave_clears_under_exclude_none_without_spatial_sources(
    make_world,
):
    world = make_world()
    listener = world.join("Listener", x=8, y=0)
    space = region()
    world.server.region_service.regions[space.id] = space
    world.server.world_acoustics.project(listener, object())
    cases = json.loads(
        (
            Path(__file__).parents[2]
            / "client/src/state/fixtures/environmentListenerContexts.json"
        ).read_text()
    )
    listener.x = 2
    await world.server.delivery.broadcast(client_position_packet(listener))
    enter = world.transport.last_packet_of_type(listener, WorldAcousticsPacket)
    assert enter.model_dump(exclude_none=True) == cases["enter"]
    await world.server.delivery.send(
        listener,
        WorldSoundPacket(
            type="world_sound",
            sound="/sounds/test.ogg",
            x=2,
            y=0,
            z=0,
            acousticZoneId="floor:0",
            actorId=listener.id,
            localFeedback=True,
        ),
    )
    cue = world.transport.last_packet_of_type(listener, WorldSoundPacket)
    assert cue.sourceEnvironmentId == "region:room"
    assert not world.server.world_acoustics.entries[listener.id]
    listener.x = 8
    await world.server.delivery.broadcast(client_position_packet(listener))
    leave = world.transport.last_packet_of_type(listener, WorldAcousticsPacket)
    assert leave.model_dump(exclude_none=True) == cases["leave"]
    assert leave.listenerContext.environmentId is None
    assert world.server.world_acoustics.serialized_count == 0
