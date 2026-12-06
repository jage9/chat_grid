"""Issued playback leases survive overlap, elapsed time and acoustic transitions."""

import json
from pathlib import Path

from app.acoustic_zones import client_position_packet
from app.models import (
    WorldSoundPacket,
    WorldSoundInterestResultPacket,
    WorldAcousticsPacket,
    StructureRemovePacket,
    WorldRestoredPacket,
    ItemUseSoundPacket,
)


async def issue(world, listener, **fields):
    packet = WorldSoundPacket(
        type="world_sound",
        sound="/sounds/test.ogg",
        x=2,
        y=0,
        z=0,
        acousticZoneId="floor:0",
        **fields,
    )
    await world.server.delivery.send(listener, packet)
    return world.transport.last_packet_of_type(listener, WorldSoundPacket)


async def interest(world, listener, playback_id, action="begin"):
    await world.server._handle_message(
        listener,
        json.dumps(
            dict(type="world_sound_interest", playbackId=playback_id, action=action)
        ),
    )
    return world.transport.last_packet_of_type(listener, WorldSoundInterestResultPacket)


async def test_more_than_128_overlaps_survive_five_minutes_and_wall_transition(
    make_world, monkeypatch
):
    world = make_world(
        structure_presets={
            "solid": {"title": "Solid", "movementBlocked": True, "soundTransmission": 0}
        }
    )
    listener = world.join("Listener", x=0, y=0)
    wall = world.server.structure_service.add_wall(
        listener, preset_id="solid", direction="east"
    )
    now = 0
    monkeypatch.setattr(world.server.item_service, "now_ms", lambda: now)
    ids = []
    for _ in range(140):
        event = await issue(world, listener)
        assert event.acousticAdmission == "accepted" and event.acousticPlan.gain == 0
        ids.append(event.playbackId)
        assert (await interest(world, listener, event.playbackId)).accepted
    assert len(set(ids)) == 140
    now = 6 * 60 * 1000
    await issue(world, listener)  # Pending expiry runs, active instances must remain.
    session = world.server.transient_acoustics.sessions[listener.id]
    assert len(session.active) == 140
    world.server.structure_service.remove(wall.id)
    await world.server.delivery.broadcast(
        StructureRemovePacket(type="structure_remove", structureId=wall.id)
    )
    delta = world.transport.last_packet_of_type(listener, WorldAcousticsPacket)
    assert {plan.id for plan in delta.upserts} == {
        f"sound:{identity}" for identity in ids
    }
    assert all(plan.gain == 1 for plan in delta.upserts)
    for identity in ids:
        assert (await interest(world, listener, identity, "release")).accepted
    assert not session.active
    assert not world.server.world_acoustics.paths._entries


async def test_claims_are_current_session_scoped_idempotent_and_pending_only_expires(
    make_world, monkeypatch
):
    world = make_world()
    owner = world.join("Owner", x=0, y=0)
    other = world.join("Other", x=0, y=0)
    now = 0
    monkeypatch.setattr(world.server.item_service, "now_ms", lambda: now)
    event = await issue(world, owner)
    assert not (await interest(world, other, event.playbackId)).accepted
    assert (await interest(world, owner, event.playbackId)).accepted
    assert (await interest(world, owner, event.playbackId)).accepted
    assert len(world.server.transient_acoustics.sessions[owner.id].active) == 1
    pending = await issue(world, owner)
    now = 60_001
    assert not (await interest(world, owner, pending.playbackId)).accepted
    assert (
        event.playbackId in world.server.transient_acoustics.sessions[owner.id].active
    )
    assert (await interest(world, owner, event.playbackId, "release")).accepted
    assert (await interest(world, owner, event.playbackId, "release")).accepted


async def test_budget_denies_new_admission_without_evicting_old_active(make_world):
    world = make_world()
    listener = world.join("Listener", x=0, y=0)
    first = await issue(world, listener)
    await interest(world, listener, first.playbackId)
    for _ in range(4095):
        assert (await issue(world, listener)).acousticAdmission == "accepted"
    denied = await issue(world, listener)
    assert denied.acousticAdmission == "denied" and denied.acousticPlan is None
    session = world.server.transient_acoustics.sessions[listener.id]
    assert len(session.pending) + len(session.active) == 4096
    assert first.playbackId in session.active
    await interest(world, listener, next(iter(session.pending)), "release")
    assert (await issue(world, listener)).acousticAdmission == "accepted"


async def test_active_private_source_reappears_after_listener_leaves_range(make_world):
    world = make_world()
    listener = world.join("Listener", x=0, y=0)
    event = await issue(world, listener, range=5)
    await interest(world, listener, event.playbackId)
    listener.x = 100
    await world.server.delivery.broadcast(client_position_packet(listener))
    assert world.transport.last_packet_of_type(
        listener, WorldAcousticsPacket
    ).removedIds == [f"sound:{event.playbackId}"]
    listener.x = 1
    await world.server.delivery.broadcast(client_position_packet(listener))
    assert (
        world.transport.last_packet_of_type(listener, WorldAcousticsPacket)
        .upserts[0]
        .id
        == f"sound:{event.playbackId}"
    )


async def test_failed_transport_and_last_session_teardown_release_resources(
    make_world, monkeypatch
):
    world = make_world()
    listener = world.join("Listener", x=0, y=0)
    event = await issue(world, listener)
    await interest(world, listener, event.playbackId)

    async def failed(*_args):
        return False

    monkeypatch.setattr(world.transport, "deliver", failed)
    await world.server.delivery.send(
        listener,
        WorldSoundPacket(
            type="world_sound",
            sound="/sounds/test.ogg",
            x=2,
            y=0,
            z=0,
            acousticZoneId="floor:0",
        ),
    )
    assert not world.server.transient_acoustics.sessions[listener.id].pending
    world.server.transient_acoustics.release_session(listener)
    assert listener.id not in world.server.transient_acoustics.sessions
    assert not world.server.world_acoustics.private_sources
    assert not world.server.world_acoustics.paths._entries


async def test_restore_invalidates_issued_ids_and_bounded_item_use_has_server_resolved_position(
    make_world,
):
    world = make_world()
    listener = world.join("Listener", x=9, y=5, z=2)
    item = world.server.item_service.default_item(listener, "widget")
    item.x, item.y, item.z = 2, 3, 0
    item.endX, item.endY, item.endZ = 7, 6, 4
    world.server.item_service.add_item(item)
    packet = ItemUseSoundPacket(
        type="item_use_sound",
        itemId=item.id,
        sound="/sounds/test.ogg",
        x=2,
        y=3,
        z=0,
        acousticZoneId="floor:0",
        range=6,
    )
    await world.server.delivery.send(listener, packet)
    decorated = world.transport.last_packet_of_type(listener, ItemUseSoundPacket)
    assert (
        decorated.acousticPlan.x,
        decorated.acousticPlan.y,
        decorated.acousticPlan.z,
    ) == (7, 5, 2)
    await world.server.delivery.broadcast(
        WorldRestoredPacket(
            type="world_restored", items=[], structures=[], regions=[], ambiances=[]
        )
    )
    assert not (await interest(world, listener, packet.playbackId)).accepted


async def test_actual_last_disconnect_and_reconnect_cannot_claim_old_playback_ids(
    make_world,
):
    world = make_world()
    listener = world.join("Listener", x=0, y=0)
    event = await issue(world, listener)
    await interest(world, listener, event.playbackId)
    await world.server._disconnect_client(listener)
    assert listener.id not in world.server.transient_acoustics.sessions
    assert listener.id not in world.server.world_acoustics.listeners
    assert not world.server.world_acoustics.private_sources
    replacement = world.join("Reconnected", x=0, y=0)
    assert not (await interest(world, replacement, event.playbackId)).accepted
    fresh = await issue(world, replacement)
    assert fresh.playbackId != event.playbackId
    assert (await interest(world, replacement, fresh.playbackId)).accepted


async def test_real_delivery_initial_plan_matches_browser_playback_fixture(make_world):
    world = make_world(
        structure_presets={
            "solid": {"title": "Solid", "movementBlocked": True, "soundTransmission": 0}
        }
    )
    listener = world.join("Listener", x=0, y=0)
    world.server.structure_service.add_wall(
        listener, preset_id="solid", direction="east"
    )
    event = await issue(world, listener, playbackId="one")
    fixture = json.loads(
        (
            Path(__file__).parents[2]
            / "client/src/state/fixtures/transientAcoustics.json"
        ).read_text()
    )
    assert event.model_dump(exclude_none=True) == fixture


async def test_ignored_accepted_event_releases_pending_without_ever_claiming(
    make_world,
):
    """The browser's disabled-before-event path immediately submits this release."""
    world = make_world()
    listener = world.join("Listener", x=0, y=0)
    event = await issue(world, listener, playbackId="one")
    session = world.server.transient_acoustics.sessions[listener.id]
    assert event.acousticAdmission == "accepted" and event.playbackId in session.pending
    assert (await interest(world, listener, event.playbackId, "release")).accepted
    assert not session.pending and not session.active
    assert not world.server.world_acoustics.private_sources
    assert not world.server.world_acoustics.paths._entries
