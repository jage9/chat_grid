"""Surface movement timing through normal move and climb intents."""

import asyncio
import json

import pytest

from app.models import (
    ClimbRefusedPacket,
    MovementPolicyPacket,
    Platform,
    PlatformUpsertPacket,
    WelcomePacket,
    WorldSoundPacket,
)


async def send(world, client, **packet):
    await world.server._handle_message(client, json.dumps(packet))


@pytest.mark.parametrize("interval", [100, 200, 1000])
async def test_platform_cadence_rejects_early_steps_and_accepts_the_deadline(
    world, monkeypatch, interval
):
    server = world.server
    platform = server.platform_service.platform_at(5, 5, 0)
    server.platform_service.mutate(platform.id, {"travelTimeMs": interval})
    client = world.join("walker", x=5, y=5)
    now = [10_000]
    monkeypatch.setattr(server.item_service, "now_ms", lambda: now[0])
    await send(world, client, type="move", dx=1, dy=0)
    now[0] += interval - min(40, interval // 5) - 1
    await send(world, client, type="move", dx=1, dy=0)
    assert client.x == 6
    now[0] = 10_000 + interval
    await send(world, client, type="move", dx=1, dy=0)
    assert client.x == 7


@pytest.mark.parametrize("length", [0, 1])
async def test_single_step_incline_uses_its_cadence_from_either_landing(
    world, monkeypatch, length
):
    server = world.server
    server.incline_service.add(
        dict(
            name="Short stairs",
            startX=5,
            startY=5,
            startZ=0,
            direction="east",
            length=length,
            heightChangeTenths=400,
            travelTimeMs=1000,
        )
    )
    client = world.join("climber", x=5, y=5)
    release = asyncio.Event()

    async def wait_for_travel(seconds):
        assert seconds == 1
        await release.wait()

    monkeypatch.setattr(server.movement, "sleep", wait_for_travel)
    now = [10_000]
    monkeypatch.setattr(server.item_service, "now_ms", lambda: now[0])
    await send(world, client, type="move", dx=0, dy=1)
    now[0] += 200
    await send(world, client, type="move", dx=0, dy=-1)
    now[0] += 200
    observer = world.join("observer", x=5, y=6, z=40)
    downstairs = world.join("downstairs", x=5, y=6, z=0)
    world.transport.clear()
    await send(world, client, type="climb", direction="up")
    assert (client.x, client.y, client.z) == (5, 5, 0)
    assert world.transport.packets_of_type(observer, WorldSoundPacket) == []
    assert client.climb_task is not None and client.z == 0
    now[0] += 959
    await send(world, client, type="climb", direction="up")
    assert client.climb_repeat is None
    now[0] += 41
    release.set()
    await client.climb_task
    assert (client.x, client.y, client.z) == (5 + length, 5, 40)
    assert [
        p.z for p in world.transport.packets_of_type(observer, WorldSoundPacket)
    ] == [40]
    assert world.transport.packets_of_type(downstairs, WorldSoundPacket) == []
    release.clear()
    await send(world, client, type="climb", direction="down")
    assert client.climb_task is not None and client.z == 40
    release.set()
    await client.climb_task
    assert (client.x, client.y, client.z) == (5, 5, 0)


async def test_one_step_incline_uses_destination_surface_sound(world, monkeypatch):
    server = world.server
    server.incline_service.add(
        dict(
            name="Short stairs",
            startX=5,
            startY=5,
            startZ=0,
            direction="east",
            length=0,
            heightChangeTenths=400,
            travelTimeMs=100,
        )
    )
    server.platform_service.platforms = {
        "upper": Platform(
            id="upper",
            name="Upper",
            startX=5,
            startY=5,
            endX=5,
            endY=5,
            z=40,
            footstepSet="bridge",
        ),
        **server.platform_service.platforms,
    }
    monkeypatch.setattr(server.movement, "sleep", lambda _seconds: asyncio.sleep(0))
    client = world.join("climber", x=5, y=5)
    await send(world, client, type="climb", direction="up")
    if client.climb_task is not None:
        await client.climb_task
    assert client.z == 40
    cues = world.transport.packets_of_type(client, WorldSoundPacket)
    assert len(cues) == 1
    assert cues[0].sound.startswith("/sounds/steps/bridge/")
    assert cues[0].z == 40


async def test_changing_the_route_during_climb_cancels_the_arrival(world, monkeypatch):
    server = world.server
    incline = server.incline_service.add(
        dict(
            name="Ladder",
            startX=5,
            startY=5,
            startZ=0,
            direction="east",
            length=0,
            heightChangeTenths=400,
            travelTimeMs=1000,
        )
    )
    client = world.join("climber", x=5, y=5)
    release = asyncio.Event()
    monkeypatch.setattr(server.movement, "sleep", lambda seconds: release.wait())
    await send(world, client, type="climb", direction="up")
    pending = client.climb_task
    assert pending is not None
    server.incline_service.remove(incline.id)
    release.set()
    await pending
    assert client.z == 0 and client.climb_task is None
    assert world.transport.packets_of_type(client, WorldSoundPacket) == []


async def test_held_page_key_preserves_one_repeat_at_the_arrival_boundary(
    world, monkeypatch
):
    server = world.server
    server.incline_service.add(
        dict(
            name="Ramp",
            startX=5,
            startY=5,
            startZ=0,
            direction="east",
            length=2,
            heightChangeTenths=200,
            travelTimeMs=1000,
        )
    )
    client = world.join("climber", x=5, y=5)
    now = [10_000]
    release = asyncio.Semaphore(0)
    monkeypatch.setattr(server.item_service, "now_ms", lambda: now[0])
    monkeypatch.setattr(server.movement, "sleep", lambda seconds: release.acquire())
    await send(world, client, type="climb", direction="up")
    first = client.climb_task
    assert first is not None
    now[0] += 995
    for _ in range(2):
        await send(world, client, type="climb", direction="up")
    now[0] += 5
    release.release()
    await first
    second = client.climb_task
    assert client.z == 20 and second is not None and second is not first
    now[0] += 1000
    release.release()
    await second
    assert client.z == 40 and client.climb_task is None


async def test_current_surface_timing_is_projected_at_welcome_and_after_edit(world):
    server = world.server
    client = world.join("walker", x=5, y=5)
    await server._send_welcome(client)
    welcome = world.transport.last_packet_of_type(client, WelcomePacket)
    assert welcome.worldConfig["movementPolicy"] == {
        "walkMs": 200,
        "climbUpMs": 200,
        "climbDownMs": 200,
    }
    platform = server.platform_service.platform_at(5, 5, 0)
    accepted = server.platform_service.mutate(platform.id, {"travelTimeMs": 100})
    await server.delivery.broadcast(
        PlatformUpsertPacket(type="platform_upsert", platform=accepted)
    )
    policy = world.transport.last_packet_of_type(client, MovementPolicyPacket)
    assert policy.walkMs == policy.climbUpMs == policy.climbDownMs == 100


@pytest.mark.parametrize(("interval", "jitter"), [(100, 20), (200, 40), (1000, 40)])
def test_jitter_allowance_does_not_accumulate_extra_steps(world, interval, jitter):
    server = world.server
    client = world.join("walker")
    assert server.movement.consume_budget(client, 10_000, 1, interval)
    for step in range(1, 20):
        due = 10_000 + step * interval
        assert not server.movement.consume_budget(client, due - jitter - 1, 1, interval)
        assert server.movement.consume_budget(client, due - jitter, 1, interval)
        assert not server.movement.consume_budget(client, due - jitter + 1, 1, interval)
    assert client.next_movement_at_ms == 10_000 + 20 * interval


def test_steps_sent_every_160_ms_keep_a_200_ms_surface_speed(world):
    server = world.server
    client = world.join("walker")
    attempts = range(10_000, 20_000, 160)
    accepted = [
        now for now in attempts if server.movement.consume_budget(client, now, 1, 200)
    ]
    # Each early step pushes the next deadline back, so the walker never gains ground.
    for count, now in enumerate(accepted):
        assert now - accepted[0] >= count * 200 - 40
    assert len(accepted) <= (attempts[-1] - attempts[0]) // 200 + 1


async def test_slow_platform_edge_contact_stays_quiet_while_held(world, monkeypatch):
    server = world.server
    platform = server.platform_service.platform_at(40, 5, 0)
    server.platform_service.mutate(platform.id, {"travelTimeMs": 1000})
    client = world.join("walker", x=40, y=5)
    now = [10_000]
    monkeypatch.setattr(server.item_service, "now_ms", lambda: now[0])
    for _ in range(3):
        await send(world, client, type="move", dx=1, dy=0)
        now[0] += 1000
    assert len(world.transport.packets_of_type(client, WorldSoundPacket)) == 1


async def test_slow_incline_landing_suppresses_the_first_held_repeat(
    world, monkeypatch
):
    server = world.server
    server.incline_service.add(
        dict(
            name="Short stairs",
            startX=5,
            startY=5,
            startZ=0,
            direction="east",
            length=1,
            heightChangeTenths=400,
            travelTimeMs=1000,
        )
    )
    client = world.join("climber", x=5, y=5)
    now = [10_000]
    monkeypatch.setattr(server.item_service, "now_ms", lambda: now[0])
    await send(world, client, type="climb", direction="up")
    assert client.climb_task is not None
    await client.climb_task
    for _ in range(3):
        now[0] += 1000
        await send(world, client, type="climb", direction="up")
    assert world.transport.packets_of_type(client, ClimbRefusedPacket) == []
    now[0] += 2001
    await send(world, client, type="climb", direction="up")
    assert world.transport.packets_of_type(client, ClimbRefusedPacket) == []


@pytest.mark.parametrize("direction", ["up", "down"])
async def test_rotation_refreshes_the_selected_climb_timing(world, direction):
    server = world.server
    if direction == "up":
        flights = [(5, 5, "north", 100), (5, 5, "east", 1000)]
        client = world.join("climber", x=5, y=5, z=0, facing_deg=0)
    else:
        flights = [(5, 3, "north", 100), (3, 5, "east", 1000)]
        client = world.join("climber", x=5, y=5, z=40, facing_deg=180)
    for x, y, heading, interval in flights:
        server.incline_service.add(
            dict(
                name=heading,
                startX=x,
                startY=y,
                startZ=0,
                direction=heading,
                length=2,
                heightChangeTenths=200,
                travelTimeMs=interval,
            )
        )
    first = server.movement.policy(client)
    assert (first.climbUpMs if direction == "up" else first.climbDownMs) == 100
    for _ in range(2):
        await send(world, client, type="turn", direction="right")
    rotated = world.transport.last_packet_of_type(client, MovementPolicyPacket)
    assert (rotated.climbUpMs if direction == "up" else rotated.climbDownMs) == 1000
