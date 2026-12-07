"""Elevator movement updates spatial sound recipients before packet delivery."""

import asyncio

import pytest

from app.items.types.elevator.runtime import set_elevator_membership
from app.models import BroadcastPositionPacket, ItemUpsertPacket, WorldSoundPacket


@pytest.mark.parametrize("phase", ["exit", "travel", "arrival", "recovery"])
async def test_elevator_placement_selects_riders_during_blocked_item_write(
    world, monkeypatch, phase
):
    server, transport = world.server, world.transport
    origin_z = 80 if phase == "exit" else 0
    destination_z = 20 if phase == "travel" else 40
    rider = world.join("Rider", x=10, y=10, z=origin_z)
    riders = [rider]
    if phase in ("arrival", "recovery"):
        riders.append(world.join("Other rider", x=10, y=10, z=origin_z))
    observer = world.join("Slow observer", x=35, y=35, z=0)

    car = server.item_service.default_item(rider, "elevator")
    car.params.update(
        floorZs=[0, 40, 80],
        currentZ=destination_z if phase == "recovery" else origin_z,
        targetZ=None if phase == "exit" else 80,
        state="door_open" if phase == "exit" else "moving",
        doorOpen=phase == "exit",
    )
    server.item_service.add_item(car)
    for occupant in riders:
        set_elevator_membership(occupant, car.id)
    held = server.item_service.default_item(rider, "widget")
    held.carrierId = rider.id
    server.item_service.add_item(held)
    await server._send_welcome(observer)

    blocked_item = car if phase == "recovery" else held
    waiting, resume = asyncio.Event(), asyncio.Event()
    deliver = transport.deliver

    async def blocked(client, packet):
        if (
            client is observer
            and isinstance(packet, ItemUpsertPacket)
            and packet.item.id == blocked_item.id
        ):
            waiting.set()
            await resume.wait()
        return await deliver(client, packet)

    monkeypatch.setattr(transport, "deliver", blocked)
    committed = []
    apply_commit = server.world_acoustics._apply_commit

    def record_commit(packet):
        if isinstance(packet, BroadcastPositionPacket):
            committed.append(packet)
        apply_commit(packet)

    monkeypatch.setattr(server.world_acoustics, "_apply_commit", record_commit)
    runtime = server.item_runtime.runtimes["elevator"]
    moves = {
        "exit": lambda: runtime.use(rider, car),
        "travel": lambda: runtime._broadcast_travel_position(car, destination_z),
        "arrival": lambda: runtime._move_occupants(car, destination_z),
        "recovery": lambda: runtime._return_to_idle(car.id),
    }
    move = asyncio.create_task(moves[phase]())
    try:
        await asyncio.wait_for(waiting.wait(), 2)
        assert [occupant.z for occupant in riders] == [destination_z] * len(riders)
        assert [packet.id for packet in committed] == [actor.id for actor in riders]
        assert not transport.packets_of_type(observer, BroadcastPositionPacket)

        sound = WorldSoundPacket(
            type="world_sound",
            sound="/sounds/test.ogg",
            x=10,
            y=10,
            z=destination_z,
            acousticZoneId=f"floor:{destination_z}",
            range=1,
        )
        await asyncio.wait_for(server.delivery.broadcast(sound), 2)
        for occupant in riders:
            received = transport.packets_of_type(occupant, WorldSoundPacket)
            assert len(received) == 1
            assert received[0].playbackId == sound.playbackId
            assert received[0].acousticAdmission == "accepted"
        assert not transport.packets_of_type(observer, WorldSoundPacket)
    finally:
        resume.set()
        await asyncio.wait_for(move, 2)

    positions = transport.packets_of_type(observer, BroadcastPositionPacket)
    assert len(positions) == len(committed) == len(riders)
    for published, prepared in zip(positions, committed, strict=True):
        assert published is prepared
