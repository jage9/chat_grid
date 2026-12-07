"""Indexed transient-sound fanout admits only geometrically audible listeners."""

import asyncio
from dataclasses import replace

from app.acoustic_zones import client_position_packet
from app.item_type_handlers import ITEM_TYPE_HANDLERS
from app.models import (
    BroadcastPositionPacket,
    ItemClockAnnouncePacket,
    WorldSoundPacket,
)
from app.spatial_volumes import Bounds


async def test_sparse_world_schedules_only_indexed_in_range_sound_recipients(
    make_world, monkeypatch
):
    world = make_world(
        hearing_radius=20,
        structure_presets={"solid": {"title": "Solid", "soundTransmission": 0}},
    )
    server, delivery = world.server, world.server.delivery
    actor = world.join("Actor", x=20, y=20)
    boundary = world.join("Boundary", x=40, y=20)
    corner = world.join("AABB corner", x=40, y=40)
    for index in range(45):
        world.join(f"Sparse {index}", x=1000 + 100 * index, y=5000)
    server.structure_service.add_wall(actor, preset_id="solid", direction="east")

    # Load the listener index before guarding the roster against broad enumeration.
    server.world_acoustics.listener_candidates(Bounds(0, 0, 0, 1, 1, 1))

    class NoRosterValues(dict):
        def values(self):
            raise AssertionError("sound fanout enumerated the full client roster")

    delivery.roster = NoRosterValues(delivery.roster)
    queued = []
    queue_write = delivery._queued_write

    def record_queue(client, packets):
        queued.append(client)
        return queue_write(client, packets)

    monkeypatch.setattr(delivery, "_queued_write", record_queue)
    event = WorldSoundPacket(
        type="world_sound",
        sound="/sounds/test.ogg",
        x=actor.x,
        y=actor.y,
        z=actor.z,
        acousticZoneId="floor:0",
        range=20,
        actorId=actor.id,
    )

    await delivery.broadcast(event)

    assert {client.id for client in queued} == {actor.id, boundary.id}
    received = world.transport.packets_of_type(boundary, WorldSoundPacket)
    assert len(received) == 1
    assert received[0].acousticAdmission == "accepted"
    assert received[0].acousticPlan.gain == 0
    assert not world.transport.packets_of_type(corner, WorldSoundPacket)


async def test_position_broadcast_prepares_index_before_ordered_following_sounds(world):
    server = world.server
    server.hearing_radius = 2
    actor = world.join("Actor", x=0, y=0)
    first_listener = world.join("First listener", x=4, y=0)
    second_listener = world.join("Second listener", x=1002, y=0)
    far_listener = world.join("Far listener", x=500, y=0)
    actor.x = 2

    position = client_position_packet(actor)
    first_sound = WorldSoundPacket(
        type="world_sound",
        sound="/sounds/first.ogg",
        x=2,
        y=0,
        z=0,
        acousticZoneId="floor:0",
        range=2,
        actorId=actor.id,
    )
    second_sound = WorldSoundPacket(
        type="world_sound",
        sound="/sounds/second.ogg",
        x=1000,
        y=0,
        z=0,
        acousticZoneId="floor:0",
        range=2,
    )

    await server.delivery.broadcast(position, following=(first_sound, second_sound))

    for listener in (actor, first_listener, second_listener, far_listener):
        assert (
            len(world.transport.packets_of_type(listener, BroadcastPositionPacket)) == 1
        )
    assert [
        packet.playbackId
        for packet in world.transport.packets_of_type(actor, WorldSoundPacket)
    ] == [first_sound.playbackId]
    assert [
        packet.playbackId
        for packet in world.transport.packets_of_type(first_listener, WorldSoundPacket)
    ] == [first_sound.playbackId]
    assert [
        packet.playbackId
        for packet in world.transport.packets_of_type(second_listener, WorldSoundPacket)
    ] == [second_sound.playbackId]
    assert not world.transport.packets_of_type(far_listener, WorldSoundPacket)
    for listener, expected_sound in (
        (actor, first_sound.playbackId),
        (first_listener, first_sound.playbackId),
        (second_listener, second_sound.playbackId),
    ):
        ordered = [
            packet
            for packet in world.transport.packets_to(listener)
            if isinstance(packet, (BroadcastPositionPacket, WorldSoundPacket))
        ]
        assert len(ordered) == 2
        assert isinstance(ordered[0], BroadcastPositionPacket)
        assert isinstance(ordered[1], WorldSoundPacket)
        assert ordered[1].playbackId == expected_sound


async def test_vertical_door_near_side_is_selected_at_exact_radius(world):
    near_side = world.join("Near side", x=4, y=10)
    outside = world.join("Outside", x=3, y=10)
    event = WorldSoundPacket(
        type="world_sound",
        sound="/sounds/door.ogg",
        x=25,
        y=10,
        z=0,
        acousticZoneId="floor:0",
        range=20,
        doorOrientation="vertical",
    )

    await world.server.delivery.broadcast(event)

    delivered = world.transport.last_packet_of_type(near_side, WorldSoundPacket)
    assert delivered.acousticAdmission == "accepted"
    assert (delivered.acousticPlan.x, delivered.acousticPlan.y) == (24, 10)
    assert not world.transport.packets_of_type(outside, WorldSoundPacket)


async def test_clock_rectangle_selects_listener_on_served_floor_far_from_origin(
    world, monkeypatch
):
    listener = world.join("Upper floor listener", x=100, y=100, z=40)
    clock = world.server.item_service.default_item(listener, "clock")
    clock.x, clock.y, clock.z = 0, 0, 0
    clock.endX, clock.endY, clock.endZ = 100, 100, 40
    clock.params["servedFloors"] = [0, 40]
    handler = ITEM_TYPE_HANDLERS["clock"]
    monkeypatch.setitem(
        ITEM_TYPE_HANDLERS,
        "clock",
        replace(
            handler,
            occupied_elevations=lambda item: tuple(item.params["servedFloors"]),
        ),
    )
    world.server.item_service.add_item(clock)
    event = ItemClockAnnouncePacket(
        type="item_clock_announce",
        itemId=clock.id,
        sounds=["/sounds/clock/test.ogg"],
        x=0,
        y=0,
        z=0,
        acousticZoneId="floor:0",
        range=1,
    )

    await world.server.delivery.broadcast(event)

    delivered = world.transport.last_packet_of_type(listener, ItemClockAnnouncePacket)
    assert delivered.acousticAdmission == "accepted"
    assert (delivered.x, delivered.y, delivered.z) == (0, 0, 0)
    assert (
        delivered.acousticPlan.x,
        delivered.acousticPlan.y,
        delivered.acousticPlan.z,
    ) == (
        100,
        100,
        40,
    )


async def test_concurrent_boundary_walks_deliver_each_other_footsteps(world):
    server = world.server
    server.hearing_radius = 20
    left = world.join("Left walker", x=3, y=5)
    right = world.join("Right walker", x=25, y=5)

    await asyncio.gather(
        server._handle_message(left, '{"type":"move","dx":1,"dy":0}'),
        server._handle_message(right, '{"type":"move","dx":-1,"dy":0}'),
    )

    assert (left.x, right.x) == (4, 24)
    left_sounds = world.transport.packets_of_type(left, WorldSoundPacket)
    right_sounds = world.transport.packets_of_type(right, WorldSoundPacket)
    assert any(sound.actorId == right.id for sound in left_sounds)
    assert any(sound.actorId == left.id for sound in right_sounds)


async def test_queued_sound_rechecks_range_after_listener_moves(world, monkeypatch):
    emitter = world.join("Emitter", x=0, y=0)
    listener = world.join("Delayed listener", x=1, y=0)
    world.server.world_acoustics.listener_candidates(Bounds(0, 0, 0, 1, 1, 1))
    await listener.delivery_lock.acquire()
    queued = asyncio.Event()
    delivery = world.server.delivery
    queue_write = delivery._queued_write

    def signal_queued(client, packets):
        if client is listener:
            queued.set()
        return queue_write(client, packets)

    monkeypatch.setattr(delivery, "_queued_write", signal_queued)
    event = WorldSoundPacket(
        type="world_sound",
        sound="/sounds/test.ogg",
        x=emitter.x,
        y=emitter.y,
        z=emitter.z,
        acousticZoneId="floor:0",
        range=5,
    )
    broadcast = asyncio.create_task(delivery.broadcast(event))
    try:
        await asyncio.wait_for(queued.wait(), 2)
        listener.x = 100
        delivery.prepare(client_position_packet(listener))
    finally:
        listener.delivery_lock.release()
    await asyncio.wait_for(broadcast, 2)

    assert not world.transport.packets_of_type(listener, WorldSoundPacket)
