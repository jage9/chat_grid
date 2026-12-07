"""Preselected audio retains admission barriers and authoritative relocation."""

import asyncio
import json

from app.builder_authoring import revision
from app.models import (
    BroadcastPositionPacket,
    Platform,
    PlatformRemovePacket,
    WelcomePacket,
    WorldSoundPacket,
)


async def test_joining_sound_waits_for_earlier_welcome_projections(world, monkeypatch):
    existing = world.join("Existing", x=0, y=0)
    world.server.world_acoustics.project(existing, object())
    joining = world.connect("Joining", x=2, y=0)
    joining.authenticated = True
    joining.admission_barrier = asyncio.Event()
    delivery = world.server.delivery
    delivery.pending_admissions[joining.websocket] = joining
    snapshot = world.server._welcome_packet(joining)
    marker = {"initial": True}
    delivery._ordered_projections[WelcomePacket].insert(0, lambda *_: marker)
    waiting, resume, selected = asyncio.Event(), asyncio.Event(), asyncio.Event()
    original = world.transport.deliver
    recipients = world.server.transient_acoustics.recipients

    def selecting(event):
        result = recipients(event)
        assert joining in result
        selected.set()
        return result

    delivery._recipient_selectors[WorldSoundPacket] = selecting

    async def blocked(client, packet):
        if client is joining and packet is marker:
            waiting.set()
            await resume.wait()
        return await original(client, packet)

    monkeypatch.setattr(world.transport, "deliver", blocked)
    async with asyncio.timeout(2):
        admitting = asyncio.create_task(delivery.admit(joining, snapshot))
        await waiting.wait()
        sounding = asyncio.create_task(
            delivery.broadcast(
                WorldSoundPacket(
                    type="world_sound",
                    sound="/sounds/test.ogg",
                    x=0,
                    y=0,
                    z=0,
                    acousticZoneId="floor:0",
                )
            )
        )
        try:
            await selected.wait()
            assert joining.id not in world.server.world_acoustics.listeners
            assert not world.transport.packets_of_type(joining, WorldSoundPacket)
        finally:
            resume.set()
            await admitting
            await sounding
    assert (
        world.transport.last_packet_of_type(joining, WorldSoundPacket).acousticAdmission
        == "accepted"
    )
    assert joining.websocket not in delivery.pending_admissions


async def test_platform_relocation_indexes_before_its_raw_publication(
    world, monkeypatch
):
    server = world.server
    server.platform_service.platforms = {
        "spawn": Platform(
            id="spawn", name="Spawn", startX=0, endX=4, startY=0, endY=4, z=0
        ),
        "removed": Platform(
            id="removed",
            name="Removed",
            startX=100,
            endX=104,
            startY=100,
            endY=104,
            z=0,
        ),
    }
    builder = world.join("Builder", x=1, y=1)
    occupant = world.join("Occupant", x=101, y=101)
    server.world_acoustics.project(builder, object())
    waiting, resume = asyncio.Event(), asyncio.Event()
    selected = asyncio.Event()
    original = world.transport.deliver
    recipients = server.transient_acoustics.recipients

    def selecting(event):
        result = recipients(event)
        assert occupant in result
        selected.set()
        return result

    server.delivery._recipient_selectors[WorldSoundPacket] = selecting

    async def blocked(client, packet):
        if isinstance(packet, PlatformRemovePacket):
            waiting.set()
            await resume.wait()
        return await original(client, packet)

    monkeypatch.setattr(world.transport, "deliver", blocked)
    async with asyncio.timeout(2):
        deleting = asyncio.create_task(
            server._handle_message(
                builder,
                json.dumps(
                    dict(
                        type="platform_delete",
                        platformId="removed",
                        requestId="delete",
                        expectedRevision=revision(
                            server.platform_service.platforms["removed"]
                        ),
                    )
                ),
            )
        )
        sounding = None
        try:
            await waiting.wait()
            assert (occupant.x, occupant.y) == (0, 0)
            sounding = asyncio.create_task(
                server.delivery.broadcast(
                    WorldSoundPacket(
                        type="world_sound",
                        sound="/sounds/test.ogg",
                        x=0,
                        y=0,
                        z=0,
                        acousticZoneId="floor:0",
                        range=5,
                    )
                )
            )
            await selected.wait()
            assert not world.transport.packets_of_type(
                occupant, BroadcastPositionPacket
            )
        finally:
            resume.set()
            await deleting
            if sounding is not None:
                await sounding
    assert (
        world.transport.last_packet_of_type(
            occupant, WorldSoundPacket
        ).acousticAdmission
        == "accepted"
    )
