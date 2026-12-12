"""Issued playback leases survive overlap, elapsed time and acoustic transitions."""

import asyncio
import json
from pathlib import Path

import pytest

from app.acoustic_zones import client_position_packet
from app.models import (
    EffectStage,
    Incline,
    NamedRegion,
    WorldSoundPacket,
    WorldSoundInterestResultPacket,
    WorldAcousticsPacket,
    StructureRemovePacket,
    WorldRestoredPacket,
    ItemUseSoundPacket,
    ItemClockAnnouncePacket,
)
from app.world_audio_sources import WorldAudioSource
from .conftest import make_elevator


async def issue(world, listener, *, x=2, **fields):
    packet = WorldSoundPacket(
        type="world_sound",
        sound="/sounds/test.ogg",
        x=x,
        y=0,
        z=0,
        acousticZoneId="floor:0",
        **fields,
    )
    await world.server.delivery.send(listener, packet)
    return world.transport.last_packet_of_type(listener, WorldSoundPacket)


async def interest(world, listener, playback_id, action="begin"):
    before = len(
        world.transport.packets_of_type(listener, WorldSoundInterestResultPacket)
    )
    await world.server._handle_message(
        listener,
        json.dumps(
            dict(type="world_sound_interest", playbackId=playback_id, action=action)
        ),
    )
    replies = world.transport.packets_of_type(listener, WorldSoundInterestResultPacket)[
        before:
    ]
    if replies:
        assert replies == [
            WorldSoundInterestResultPacket(
                playbackId=playback_id, action="begin", accepted=False
            )
        ]
    return replies[0] if replies else None


async def test_unchanged_begin_keeps_the_entry_and_skips_the_already_delivered_plan(
    make_world,
):
    world = make_world(
        structure_presets={"solid": {"title": "Solid", "soundTransmission": 0}},
    )
    server = world.server
    listener = world.join("Listener", x=0, y=0)
    wall = server.structure_service.add_wall(
        listener, preset_id="solid", direction="east"
    )
    await server._send_welcome(listener)
    event = await issue(world, listener)
    assert event.acousticPlan.gain == 0
    session = server.transient_acoustics.sessions[listener.id]
    assert session.pending[event.playbackId].initial_plan == event.acousticPlan
    world.transport.clear()

    assert await interest(world, listener, event.playbackId) is None
    assert world.transport.packets_to(listener) == []
    assert session.active[event.playbackId].initial_plan is None
    identity = event.acousticPlan.id
    acoustics = server.world_acoustics
    assert acoustics.entries[listener.id][identity].plan.evaluate().gain == 0
    assert (listener.id, identity) in acoustics.paths._entries

    server.structure_service.remove(wall.id)
    await server.delivery.broadcast(
        StructureRemovePacket(type="structure_remove", structureId=wall.id)
    )
    update = world.transport.last_packet_of_type(listener, WorldAcousticsPacket)
    assert [(source.id, source.gain) for source in update.upserts] == [(identity, 1)]


async def test_begin_reset_contains_the_inline_plan_even_when_identical(make_world):
    world = make_world()
    listener = world.join("Listener", x=0, y=0)
    event = await issue(world, listener)
    assert await interest(world, listener, event.playbackId) is None
    update = world.transport.last_packet_of_type(listener, WorldAcousticsPacket)
    assert update.reset
    assert update.upserts == [event.acousticPlan]


@pytest.mark.parametrize("move_before_issue", [False, True])
async def test_begin_supplies_changed_environment_plan_or_listener_context(
    make_world, move_before_issue
):
    world = make_world()
    server = world.server
    listener = world.join("Listener", x=0, y=0)
    region = NamedRegion(
        id="hall",
        name="Hall",
        startZ=0,
        endZ=0,
        startX=4,
        startY=0,
        endX=6,
        endY=1,
        effects=[EffectStage(effect="low_pass")],
    )
    server.region_service.regions[region.id] = region
    await server._send_welcome(listener)
    if move_before_issue:
        listener.x = 5
    event = await issue(world, listener)
    assert event.acousticPlan.listenerEnvironmentId == (
        "region:hall" if move_before_issue else None
    )
    if not move_before_issue:
        listener.x = 5
        await server.delivery.broadcast(client_position_packet(listener))
    world.transport.clear()

    assert await interest(world, listener, event.playbackId) is None
    update = world.transport.last_packet_of_type(listener, WorldAcousticsPacket)
    assert update.listenerContext.environmentId == "region:hall"
    if move_before_issue:
        assert update.upserts == []
        return
    assert len(update.upserts) == 1
    assert update.upserts[0].id == event.acousticPlan.id
    assert update.upserts[0].listenerEnvironmentId == "region:hall"
    assert update.upserts[0].sourceEnvironmentId is None


async def test_reissued_sound_compares_current_geometry_to_its_first_delivered_plan(
    make_world,
):
    world = make_world(
        structure_presets={"solid": {"title": "Solid", "soundTransmission": 0}}
    )
    server = world.server
    listener = world.join("Listener", x=0, y=0)
    await server._send_welcome(listener)
    packet = WorldSoundPacket(
        type="world_sound",
        sound="/sounds/test.ogg",
        x=2,
        y=0,
        z=0,
        acousticZoneId="floor:0",
    )
    await server.delivery.send(listener, packet)
    initial = world.transport.last_packet_of_type(
        listener, WorldSoundPacket
    ).acousticPlan
    assert initial.gain == 1
    wall = server.structure_service.add_wall(
        listener, preset_id="solid", direction="east"
    )
    await server._publish_door_wall(wall)
    await server.delivery.send(listener, packet)
    reissued = world.transport.last_packet_of_type(
        listener, WorldSoundPacket
    ).acousticPlan
    assert reissued.gain == 0
    world.transport.clear()

    assert await interest(world, listener, packet.playbackId) is None
    update = world.transport.last_packet_of_type(listener, WorldAcousticsPacket)
    assert update.upserts == [reissued]


async def test_begin_resends_an_equal_phase_to_preserve_interpolation_clock(
    make_world, monkeypatch
):
    world = make_world()
    server = world.server
    listener = world.join("Listener", x=0, y=0)
    monkeypatch.setattr(server.item_service, "now_ms", lambda: 1000)
    cabin = make_elevator(server, x=2, y=0)
    server.elevator_runtime._begin_phase(cabin.id, "opening", 1.0)
    await server._send_welcome(listener)
    packet = WorldSoundPacket(
        type="world_sound",
        sound="/sounds/test.ogg",
        x=2,
        y=0,
        z=0,
        acousticZoneId=f"elevator:{cabin.id}",
    )
    await server.delivery.send(listener, packet)
    plan = world.transport.last_packet_of_type(listener, WorldSoundPacket).acousticPlan
    assert plan.barriers[0].phase is not None
    world.transport.clear()

    assert await interest(world, listener, packet.playbackId) is None
    update = world.transport.last_packet_of_type(listener, WorldAcousticsPacket)
    assert not update.reset
    assert update.upserts == [plan]


async def test_begin_replans_when_initial_write_has_not_completed(
    make_world, monkeypatch
):
    world = make_world()
    server = world.server
    listener = world.join("Listener", x=0, y=0)
    await server._send_welcome(listener)
    world.transport.clear()
    received = asyncio.Event()
    finish_write = asyncio.Event()
    claimed = asyncio.Event()
    deliver = world.transport.deliver
    begin_private = server.world_acoustics.begin_private

    async def delayed(client, packet):
        result = await deliver(client, packet)
        if isinstance(packet, WorldSoundPacket):
            received.set()
            await finish_write.wait()
        return result

    def record_claim(client, source):
        begin_private(client, source)
        claimed.set()

    monkeypatch.setattr(world.transport, "deliver", delayed)
    monkeypatch.setattr(server.world_acoustics, "begin_private", record_claim)
    packet = WorldSoundPacket(
        type="world_sound",
        sound="/sounds/test.ogg",
        x=2,
        y=0,
        z=0,
        acousticZoneId="floor:0",
    )
    async with asyncio.timeout(2):
        writing = asyncio.create_task(server.delivery.send(listener, packet))
        try:
            await received.wait()
            claim = asyncio.create_task(interest(world, listener, packet.playbackId))
            await claimed.wait()
        finally:
            finish_write.set()
            await writing
        assert await claim is None
    inline = world.transport.last_packet_of_type(
        listener, WorldSoundPacket
    ).acousticPlan
    update = world.transport.last_packet_of_type(listener, WorldAcousticsPacket)
    assert update.upserts == [inline]


async def test_empty_index_and_distant_wall_deliver_identical_acoustic_packets(
    make_world,
):
    async def packets(with_wall):
        world = make_world(structure_presets={"solid": {"soundTransmission": 0}})
        server = world.server
        listener = world.join("Listener", client_id="listener", x=0, y=0)
        cabin = make_elevator(server, x=2, y=0)
        server.elevator_service.elevators["car"] = cabin.model_copy(
            update={"id": "car"}
        )
        del server.elevator_service.elevators[cabin.id]
        if with_wall:
            builder = world.join("Builder", x=20, y=20)
            server.structure_service.add_wall(
                builder, preset_id="solid", direction="east"
            )

        for idx, (zone, z, x) in enumerate(
            [
                ("floor:0", 0, 2),
                ("elevator:car", 0, 2),
                ("floor:1", 1, 2),
                ("floor:0", 0, 1000),
            ]
        ):
            packet = WorldSoundPacket(
                type="world_sound",
                sound="/sounds/test.ogg",
                playbackId=f"sound-{idx}",
                x=x,
                y=0,
                z=z,
                acousticZoneId=zone,
            )
            await server.delivery.send(listener, packet)
        emitted = world.transport.packets_of_type(listener, WorldSoundPacket)
        assert [event.acousticAdmission for event in emitted] == [
            "accepted",
            "accepted",
            "accepted",
        ]
        assert emitted[1].acousticPlan.barriers[0].soundTransmission == 0.25
        return [event.model_dump_json(exclude_none=True) for event in emitted]

    assert await packets(with_wall=False) == await packets(with_wall=True)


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
        assert await interest(world, listener, event.playbackId) is None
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
        assert await interest(world, listener, identity, "release") is None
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
    assert await interest(world, other, event.playbackId) is not None
    assert await interest(world, owner, event.playbackId) is None
    assert await interest(world, owner, event.playbackId) is None
    assert len(world.server.transient_acoustics.sessions[owner.id].active) == 1
    pending = await issue(world, owner)
    now = 60_001
    assert await interest(world, owner, pending.playbackId) is not None
    assert (
        event.playbackId in world.server.transient_acoustics.sessions[owner.id].active
    )
    before = len(world.transport.packets_of_type(owner, WorldAcousticsPacket))
    assert await interest(world, owner, event.playbackId, "release") is None
    deltas = world.transport.packets_of_type(owner, WorldAcousticsPacket)
    assert len(deltas) == before + 1
    assert deltas[-1].removedIds == [f"sound:{event.playbackId}"]
    assert await interest(world, owner, event.playbackId, "release") is None
    assert world.transport.packets_of_type(owner, WorldAcousticsPacket) == deltas


async def test_budget_denies_new_admission_without_evicting_old_active(make_world):
    world = make_world()
    listener = world.join("Listener", x=0, y=0)
    first = await issue(world, listener)
    await interest(world, listener, first.playbackId)
    for _ in range(4095):
        assert (await issue(world, listener)).acousticAdmission == "accepted"
    before = world.transport.packets_to(listener)
    await world.server.delivery.send(
        listener,
        WorldSoundPacket(
            type="world_sound",
            sound="/sounds/test.ogg",
            x=1000,
            y=0,
            z=0,
            acousticZoneId="floor:0",
        ),
    )
    assert world.transport.packets_to(listener) == before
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


@pytest.mark.parametrize("claimed", [False, True])
async def test_reissued_sound_retains_its_ticket_but_is_not_sent_out_of_range(
    make_world, claimed
):
    world = make_world()
    listener = world.join("Listener", x=0, y=0)
    packet = WorldSoundPacket(
        type="world_sound",
        sound="/sounds/test.ogg",
        x=2,
        y=0,
        z=0,
        acousticZoneId="floor:0",
        range=5,
    )
    await world.server.delivery.send(listener, packet)
    if claimed:
        assert await interest(world, listener, packet.playbackId) is None
    session = world.server.transient_acoustics.sessions[listener.id]
    tickets = session.active if claimed else session.pending
    original = tickets[packet.playbackId]

    listener.x = 30
    await world.server.delivery.broadcast(client_position_packet(listener))
    world.transport.clear()
    await world.server.delivery.send(listener, packet)
    assert world.transport.packets_of_type(listener, WorldSoundPacket) == []
    assert tickets[packet.playbackId] is original

    listener.x = 1
    await world.server.delivery.broadcast(client_position_packet(listener))
    assert tickets[packet.playbackId] is original
    if claimed:
        delta = world.transport.last_packet_of_type(listener, WorldAcousticsPacket)
        assert [plan.id for plan in delta.upserts] == [f"sound:{packet.playbackId}"]
    await world.server.delivery.send(listener, packet)
    reissued = world.transport.last_packet_of_type(listener, WorldSoundPacket)
    assert reissued.acousticAdmission == "accepted"
    assert (reissued.acousticPlan.x, reissued.acousticPlan.acousticZoneId) == (
        2,
        "floor:0",
    )


async def test_warm_movement_checks_only_local_and_previous_private_candidates(
    make_world, monkeypatch
):
    world = make_world()
    listener = world.join("Listener", x=0, y=0)
    other = world.join("Other", x=1, y=0)
    unrelated = await issue(world, other, range=4)
    await interest(world, other, unrelated.playbackId)
    anchors = []
    for x in range(0, 320, 20):
        listener.x = x
        await world.server.delivery.broadcast(client_position_packet(listener))
        event = await issue(world, listener, x=x + 2, range=4)
        await interest(world, listener, event.playbackId)
        anchors.append(f"sound:{event.playbackId}")

    checked = []
    original = WorldAudioSource.admission_point

    def admission_point(source, point):
        checked.append(source.id)
        return original(source, point)

    monkeypatch.setattr(WorldAudioSource, "admission_point", admission_point)
    world.transport.clear()
    listener.x = 1
    await world.server.delivery.broadcast(client_position_packet(listener))
    assert set(checked) == {anchors[0], anchors[-1]}
    delta = world.transport.last_packet_of_type(listener, WorldAcousticsPacket)
    assert [plan.id for plan in delta.upserts] == [anchors[0]]
    assert delta.removedIds == [anchors[-1]]
    assert not world.transport.packets_of_type(other, WorldAcousticsPacket)

    await interest(world, listener, anchors[0].removeprefix("sound:"), "release")
    checked.clear()
    listener.x = 2
    await world.server.delivery.broadcast(client_position_packet(listener))
    assert not checked


async def test_carried_clock_emits_at_current_position_and_keeps_its_emission_anchor(
    make_world,
):
    world = make_world()
    listener = world.join("Listener", x=0, y=0)
    carrier = world.join("Carrier", x=1, y=0)
    clock = world.server.item_service.default_item(carrier, "clock")
    clock.carrierId = carrier.id
    clock.params.update(emitRange=12, emitSound="")
    world.server.item_service.add_item(clock)
    ramp = Incline(
        id="ramp",
        name="Ramp",
        startX=4,
        startY=0,
        startZ=0,
        direction="east",
        length=2,
        stepLengthTenths=5,
        heightChangeTenths=5,
    )
    world.server.incline_service.inclines[ramp.id] = ramp
    carrier.x = 4
    carrier.incline_id, carrier.incline_progress = ramp.id, 1
    await world.server.delivery.broadcast(client_position_packet(carrier))

    async def announce():
        await world.server.item_runtime.runtimes["clock"].broadcast_announcement(
            clock, top_of_hour=True, alarm=False
        )
        return world.transport.last_packet_of_type(listener, ItemClockAnnouncePacket)

    first = await announce()
    assert first.acousticAdmission == "accepted"
    assert len(first.sounds) > 1
    assert first.x == first.acousticPlan.x == 4.5
    assert first.z == first.acousticPlan.z == 0.5
    await interest(world, listener, first.playbackId)
    carrier.incline_id = carrier.incline_progress = None
    carrier.x = 8
    await world.server.delivery.broadcast(client_position_packet(carrier))
    second = await announce()
    assert second.acousticAdmission == "accepted"
    assert second.x == second.acousticPlan.x == 8
    assert second.playbackId != first.playbackId

    listener.x = 40
    await world.server.delivery.broadcast(client_position_packet(listener))
    listener.x = 5
    await world.server.delivery.broadcast(client_position_packet(listener))
    delta = world.transport.last_packet_of_type(listener, WorldAcousticsPacket)
    assert [(plan.id, plan.x) for plan in delta.upserts] == [
        (f"sound:{first.playbackId}", 4.5)
    ]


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


async def test_failed_sound_write_finishing_after_disconnect_cannot_recreate_session(
    make_world, monkeypatch
):
    world = make_world()
    account = world.server.auth_service.register(
        "listener", "fixture-password", role="user"
    )
    listener = world.join("Listener", user_id=account.user.id, x=0, y=0)
    waiting = asyncio.Event()
    finish = asyncio.Event()

    async def failed(_client, packet):
        assert isinstance(packet, WorldSoundPacket)
        assert packet.acousticAdmission == "accepted"
        waiting.set()
        await finish.wait()
        return False

    monkeypatch.setattr(world.transport, "deliver", failed)
    packet = WorldSoundPacket(
        type="world_sound",
        sound="/sounds/test.ogg",
        x=2,
        y=0,
        z=0,
        acousticZoneId="floor:0",
    )
    async with asyncio.timeout(2):
        delivery = asyncio.create_task(world.server.delivery.send(listener, packet))
        try:
            await waiting.wait()
            assert (
                packet.playbackId
                in world.server.transient_acoustics.sessions[listener.id].pending
            )
            await world.server._disconnect_client(listener)
            assert listener.id not in world.server.transient_acoustics.sessions
        finally:
            finish.set()
            await delivery
    assert listener.id not in world.server.transient_acoustics.sessions


@pytest.mark.parametrize(
    ("orientation", "first", "other", "near_side"),
    [
        ("horizontal", (4, 2), (4, 6), (4, 3)),
        ("vertical", (2, 4), (6, 4), (3, 4)),
    ],
)
async def test_positional_door_sound_reuses_the_admitted_point_and_freezes_its_side(
    make_world, monkeypatch, orientation, first, other, near_side
):
    world = make_world()
    first_listener = world.join("First", x=first[0], y=first[1])
    other_listener = world.join("Other", x=other[0], y=other[1])
    packet = WorldSoundPacket(
        type="world_sound",
        sound="/sounds/test.ogg",
        x=4,
        y=4,
        z=0,
        acousticZoneId="floor:0",
        doorOrientation=orientation,
    )
    resolved = []
    point = WorldAudioSource.point

    def count(source, listener):
        resolved.append(source)
        return point(source, listener)

    monkeypatch.setattr(WorldAudioSource, "point", count)
    await world.server.delivery.broadcast(packet)
    # Preselection checks each side once; final admission resolves it once again.
    assert len(resolved) == 4
    for listener, expected in ((first_listener, near_side), (other_listener, (4, 4))):
        event = world.transport.last_packet_of_type(listener, WorldSoundPacket)
        plan = event.acousticPlan
        assert (plan.x, plan.y, plan.z, plan.acousticZoneId) == (
            *expected,
            0,
            "floor:0",
        )
        pending = world.server.transient_acoustics.sessions[listener.id].pending
        assert any(pending[packet.playbackId].source is source for source in resolved)

    first_listener.x, first_listener.y = other
    await world.server.delivery.broadcast(client_position_packet(first_listener))
    assert await interest(world, first_listener, packet.playbackId) is None
    entry = world.server.world_acoustics.entries[first_listener.id][
        f"sound:{packet.playbackId}"
    ]
    assert (entry.source.x, entry.source.y, entry.source.z) == (*near_side, 0)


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
    assert await interest(world, listener, packet.playbackId) is not None
    fresh = await issue(world, listener, x=listener.x)
    assert fresh.acousticAdmission == "accepted"
    assert fresh.playbackId != packet.playbackId
    session = world.server.transient_acoustics.sessions[listener.id]
    assert await interest(world, listener, fresh.playbackId) is None
    assert fresh.playbackId in session.active
    assert await interest(world, listener, fresh.playbackId, "release") is None
    assert not session.active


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
    assert await interest(world, replacement, event.playbackId) is not None
    fresh = await issue(world, replacement)
    assert fresh.playbackId != event.playbackId
    assert await interest(world, replacement, fresh.playbackId) is None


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
    before = world.transport.packets_to(listener)
    assert await interest(world, listener, event.playbackId, "release") is None
    assert world.transport.packets_to(listener) == before
    assert not session.pending and not session.active
    assert not world.server.world_acoustics.private_sources
    assert not world.server.world_acoustics.paths._entries
