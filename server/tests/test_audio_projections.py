"""Clients consume grid audiences and movement cues through normal delivery."""

import pytest

from app.acoustic_zones import client_position_packet
from app.models import (
    BroadcastTeleportCompletePacket,
    ItemUpsertPacket,
    FootstepSet,
    MovementCuePacket,
    Travelator,
    UserLeftPacket,
    VoiceSubscriptionsPacket,
    WelcomePacket,
    WorldItem,
)


def welcome(world, actor):
    return WelcomePacket(
        type="welcome",
        id=actor.id,
        player={
            "id": actor.id,
            "nickname": actor.nickname,
            "x": actor.x,
            "y": actor.y,
            "z": actor.z,
            "facingDeg": actor.facing_deg,
            "acousticZoneId": "floor:0",
        },
        users=[],
    )


def elevator(world, *, state="moving"):
    item = WorldItem(
        id="car",
        type="elevator",
        title="Lift",
        x=0,
        y=0,
        z=0,
        createdBy="owner",
        updatedBy="owner",
        createdByName="Owner",
        updatedByName="Owner",
        createdAt=0,
        updatedAt=0,
        version=1,
        capabilities=[],
        params={"state": state},
    )
    world.server.items[item.id] = item
    return item


@pytest.mark.asyncio
async def test_voice_audience_uses_3d_range_and_updates_for_both_moving_parties(world):
    listener = world.join("listener", x=0, y=0)
    speaker = world.join("speaker", x=3, y=4, z=12)
    world.server.hearing_radius = 13
    await world.server.delivery.broadcast(client_position_packet(speaker))
    assert world.transport.last_packet_of_type(
        listener, VoiceSubscriptionsPacket
    ).peerIds == [speaker.id]
    assert world.transport.last_packet_of_type(
        speaker, VoiceSubscriptionsPacket
    ).peerIds == [listener.id]
    speaker.z = 13
    await world.server.delivery.broadcast(client_position_packet(speaker))
    assert (
        world.transport.last_packet_of_type(listener, VoiceSubscriptionsPacket).peerIds
        == []
    )
    assert (
        world.transport.last_packet_of_type(speaker, VoiceSubscriptionsPacket).peerIds
        == []
    )
    listener.z = 1
    await world.server.delivery.broadcast(client_position_packet(listener))
    assert world.transport.last_packet_of_type(
        listener, VoiceSubscriptionsPacket
    ).peerIds == [speaker.id]
    assert world.transport.last_packet_of_type(
        speaker, VoiceSubscriptionsPacket
    ).peerIds == [listener.id]


def test_cabin_audience_keeps_passengers_connected_and_preloads_parked_car(world):
    listener = world.join("listener", x=0, y=0, elevator_id="car")
    passenger = world.join("passenger", x=0, y=0, elevator_id="car")
    outsider = world.join("outsider", x=0, y=0)
    cabin = elevator(world)
    projection = world.server.audio_projections
    packet = projection.voice(listener, welcome(world, listener))
    assert packet.peerIds == [passenger.id]
    for state in ("idle", "opening", "door_open", "closing", "arriving"):
        cabin.params["state"] = state
        packet = projection.voice(listener, welcome(world, listener))
        assert set(packet.peerIds) == {passenger.id, outsider.id}
    outsider.revoked = True
    assert projection.voice(listener, welcome(world, listener)).peerIds == [
        passenger.id
    ]


@pytest.mark.asyncio
async def test_departure_clears_audience_even_while_connection_still_in_roster(world):
    listener = world.join("listener")
    speaker = world.join("speaker")
    await world.server.delivery.broadcast(client_position_packet(speaker))
    await world.server.delivery.broadcast(
        UserLeftPacket(type="user_left", id=speaker.id), exclude=speaker
    )
    assert (
        world.transport.last_packet_of_type(listener, VoiceSubscriptionsPacket).peerIds
        == []
    )


@pytest.mark.asyncio
async def test_movement_projects_surface_for_each_client_and_repeated_positions_are_silent(
    world,
):
    actor = world.join("walker", x=0, y=0)
    listener = world.join("listener", x=2, y=0)
    world.server.platform_service.platforms["ground"].footstepSet = "bridge"
    world.server.platform_service.__dict__["footstep_sets"] = [
        FootstepSet(id="default", title="Default", urls=["/sounds/default.ogg"]),
        FootstepSet(id="bridge", title="Bridge", urls=["/sounds/bridge.ogg"]),
    ]
    for peer in (actor, listener):
        await world.server.delivery.send(peer, welcome(world, peer))
    actor.x = 1
    position = client_position_packet(actor)
    position.movement = "walk"
    await world.server.delivery.broadcast(position)
    for peer in (actor, listener):
        cue = world.transport.last_packet_of_type(peer, MovementCuePacket)
        assert cue.id == actor.id and cue.kind == "step"
        assert cue.sounds == ["/sounds/bridge.ogg"]
    world.transport.clear()
    await world.server.delivery.broadcast(position)
    assert not world.transport.packets_of_type(actor, MovementCuePacket)
    assert not world.transport.packets_of_type(listener, MovementCuePacket)


@pytest.mark.asyncio
async def test_teleport_or_fall_to_entrance_replaces_step_once_and_forced_belt_motion_is_silent(
    world,
):
    actor = world.join("walker", x=0, y=0)
    world.server.travelator_service.travelators["belt"] = Travelator(
        id="belt",
        name="Belt",
        floorZ=40,
        startX=3,
        startY=4,
        endX=8,
        endY=4,
    )
    await world.server.delivery.send(actor, welcome(world, actor))
    actor.x, actor.y, actor.z = 3, 4, 40
    packet = client_position_packet(actor)
    await world.server.delivery.broadcast(packet)
    cue = world.transport.last_packet_of_type(actor, MovementCuePacket)
    assert cue.kind == "entrance" and cue.sounds == ["/sounds/travelator_entrance.ogg"]
    world.transport.clear()
    await world.server.delivery.broadcast(
        BroadcastTeleportCompletePacket(
            type="teleport_complete",
            id=actor.id,
            x=3,
            y=4,
            z=40,
            facingDeg=0,
            acousticZoneId="floor:40",
        )
    )
    await world.server.delivery.broadcast(packet)
    actor.x = 4
    packet = client_position_packet(actor)
    packet.movement = "travelator"
    await world.server.delivery.broadcast(packet)
    assert not world.transport.packets_of_type(actor, MovementCuePacket)


@pytest.mark.asyncio
async def test_cabin_state_publication_refreshes_the_audience(world):
    listener = world.join("listener", elevator_id="car")
    outsider = world.join("outsider")
    cabin = elevator(world)
    await world.server.delivery.broadcast(
        ItemUpsertPacket(type="item_upsert", item=cabin)
    )
    assert (
        world.transport.last_packet_of_type(listener, VoiceSubscriptionsPacket).peerIds
        == []
    )
    cabin.params["state"] = "opening"
    await world.server.delivery.broadcast(
        ItemUpsertPacket(type="item_upsert", item=cabin)
    )
    assert world.transport.last_packet_of_type(
        listener, VoiceSubscriptionsPacket
    ).peerIds == [outsider.id]


@pytest.mark.asyncio
async def test_join_baseline_allows_the_new_peers_first_actual_step(world):
    listener = world.join("listener", x=0, y=0)
    await world.server.delivery.send(listener, welcome(world, listener))
    newcomer = world.join("newcomer", x=1, y=0)
    await world.server.delivery.broadcast(client_position_packet(newcomer))
    assert not world.transport.packets_of_type(listener, MovementCuePacket)
    newcomer.x = 2
    packet = client_position_packet(newcomer)
    packet.movement = "walk"
    await world.server.delivery.broadcast(packet)
    assert (
        world.transport.last_packet_of_type(listener, MovementCuePacket).id
        == newcomer.id
    )


@pytest.mark.asyncio
async def test_single_speaker_move_rechecks_linear_pairs(world, monkeypatch):
    peers = [world.join(str(index), x=index, y=0) for index in range(12)]
    for peer in peers:
        await world.server.delivery.send(peer, welcome(world, peer))
    projection = world.server.audio_projections
    original = projection._eligible
    calls = []

    def record(actor, peer):
        calls.append((actor.id, peer.id))
        return original(actor, peer)

    monkeypatch.setattr(projection, "_eligible", record)
    mover = peers[0]
    mover.x = 1
    await world.server.delivery.broadcast(client_position_packet(mover))
    assert len(calls) <= 2 * len(peers)
