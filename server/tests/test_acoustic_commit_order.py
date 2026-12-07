"""A delayed recipient cannot replay committed acoustic geometry."""

import asyncio
from collections.abc import Callable

from app.models import (
    EffectStage,
    ItemUpsertPacket,
    NamedRegion,
    RegionUpsertPacket,
    StructureUpsertPacket,
    VoiceAcousticsPacket,
    WorldAcousticsPacket,
)


async def overlap(world, monkeypatch, slow, old, newer: Callable[[], object]):
    """Pause one write while the newer mutation reaches an independent recipient."""
    waiting = asyncio.Event()
    resume = asyncio.Event()
    fast_received = asyncio.Event()
    deliver = world.transport.deliver
    latest = None

    async def blocked(client, packet):
        if client is slow and packet is old:
            waiting.set()
            await resume.wait()
        delivered = await deliver(client, packet)
        if client is not slow and packet is latest:
            fast_received.set()
        return delivered

    with monkeypatch.context() as transport:
        transport.setattr(world.transport, "deliver", blocked)
        older_write = asyncio.create_task(world.server.delivery.broadcast(old))
        newer_write = None
        try:
            await asyncio.wait_for(waiting.wait(), 2)
            latest = newer()
            newer_write = asyncio.create_task(world.server.delivery.broadcast(latest))
            await asyncio.wait_for(fast_received.wait(), 2)
            assert latest not in world.transport.packets_to(slow)
        finally:
            resume.set()
            await asyncio.wait_for(older_write, 2)
            if newer_write is not None:
                await asyncio.wait_for(newer_write, 2)
    assert world.transport.packets_of_type(slow, type(old))[-2:] == [old, latest]


async def test_older_item_delivery_cannot_close_a_newer_open_enclosure(
    make_world, monkeypatch
):
    world = make_world(
        livekit_url="wss://voice.example.test",
        livekit_api_key="key",
        livekit_api_secret="secret",
    )
    outside = world.join("Outside", x=0, y=0)
    slow = world.join("Slow", x=1, y=0)
    car = world.server.item_service.default_item(outside, "elevator")
    car.x = 2
    world.server.item_service.add_item(car)

    def payload():
        item = world.server.item_runtime.outbound_item(car)
        return ItemUpsertPacket(type="item_upsert", item=item.model_copy(deep=True))

    old = payload()
    await world.server._send_welcome(outside)
    await world.server._send_welcome(slow)

    def opened():
        car.params.update(state="door_open", doorOpen=True)
        car.version += 1
        return payload()

    await overlap(world, monkeypatch, slow, old, opened)
    acoustics = world.server.world_acoustics
    assert acoustics.catalog.enclosures[f"elevator:{car.id}"].enclosure.is_open
    entry = acoustics.entries[slow.id][f"item:{car.id}:cabin"]
    assert entry.plan.evaluate().gain == 1.0
    await world.server.delivery.send(slow, old)
    await world.server.delivery.send(slow, old.model_copy(deep=True))
    assert acoustics.catalog.enclosures[f"elevator:{car.id}"].enclosure.is_open


async def test_older_wall_delivery_cannot_replace_newer_material(
    make_world, monkeypatch
):
    world = make_world(
        structure_presets={"solid": {"title": "Solid", "soundTransmission": 0}},
        livekit_url="wss://voice.example.test",
        livekit_api_key="key",
        livekit_api_secret="secret",
    )
    builder = world.join("Builder", x=0, y=0)
    slow = world.join("Slow", x=2, y=0)
    wall = world.server.structure_service.add_wall(
        builder, preset_id="solid", direction="east"
    )
    radio = world.server.item_service.default_item(builder, "radio_station")
    radio.params["emitSound"] = "https://example.test/radio"
    world.server.item_service.add_item(radio)

    def payload():
        return StructureUpsertPacket(
            type="structure_upsert", structure=wall.model_copy(deep=True)
        )

    old = payload()
    await world.server._send_welcome(builder)
    await world.server._send_welcome(slow)

    def clearer_wall():
        wall.soundTransmission = 0.4
        return payload()

    await overlap(world, monkeypatch, slow, old, clearer_wall)
    acoustics = world.server.world_acoustics
    assert acoustics.walls[wall.id].soundTransmission == 0.4
    assert (
        acoustics.entries[slow.id][f"item:{radio.id}:emit"].plan.evaluate().gain == 0.4
    )
    voice = world.transport.last_packet_of_type(slow, VoiceAcousticsPacket)
    assert voice.sources[0].id == builder.id and voice.sources[0].gain == 0.4
    await world.server.delivery.send(slow, old.model_copy(deep=True))
    assert acoustics.walls[wall.id].soundTransmission == 0.4


async def test_older_environment_delivery_does_not_restore_previous_coverage(
    world, monkeypatch
):
    first = world.join("First", x=5, y=0)
    slow = world.join("Slow", x=0, y=0)
    space = NamedRegion(
        id="space",
        name="Space",
        floorZ=0,
        startX=0,
        startY=0,
        endX=1,
        endY=1,
        effects=[EffectStage(effect="low_pass", value=50, amount=50, bypass=False)],
    )
    world.server.region_service.regions[space.id] = space

    def payload():
        return RegionUpsertPacket(
            type="region_upsert", region=space.model_copy(deep=True)
        )

    old = payload()
    await world.server._send_welcome(first)
    await world.server._send_welcome(slow)

    def relocated():
        space.startX, space.endX = 5, 6
        return payload()

    await overlap(world, monkeypatch, slow, old, relocated)
    acoustics = world.server.world_acoustics
    assert acoustics.environments.volumes["region:space"].bounds.min_x == 5
    assert (
        world.transport.last_packet_of_type(
            slow, WorldAcousticsPacket
        ).listenerContext.environmentId
        is None
    )
    assert (
        world.transport.last_packet_of_type(
            first, WorldAcousticsPacket
        ).listenerContext.environmentId
        == "region:space"
    )
    await world.server.delivery.send(slow, old.model_copy(deep=True))
    assert acoustics.environments.volumes["region:space"].bounds.min_x == 5
