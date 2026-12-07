"""Wheel results belong to the live item/session and cannot outlive world teardown."""

import asyncio
import pytest
from app.item_types import ItemUseResult
from app.models import BroadcastChatMessagePacket


@pytest.mark.parametrize("reason", ["item", "client", "shutdown"])
async def test_pending_wheel_announcement_cancels_with_owner(world, reason):
    actor = world.join("Spinner")
    item = world.server.item_service.default_item(actor, "wheel")
    world.server.item_service.add_item(item)
    runtime = world.server.item_runtime.runtimes["wheel"]
    entered = asyncio.Event()
    release = asyncio.Event()

    async def sleep(_seconds):
        entered.set()
        await release.wait()

    runtime.sleep = sleep
    world.transport.clear()
    runtime.schedule_result(
        actor,
        item,
        ItemUseResult(
            "spinning",
            "spinning",
            delayed_self_message="old result",
            delayed_others_message="old result",
        ),
    )
    await entered.wait()
    if reason == "item":
        await runtime.item_removed(item)
    elif reason == "client":
        await runtime.client_disconnected(actor)
    else:
        await runtime.shutdown()
    release.set()
    await asyncio.sleep(0)
    assert not runtime.tasks
    assert not world.transport.packets_of_type(actor, BroadcastChatMessagePacket)


async def test_independent_wheel_spins_keep_their_own_results(world):
    actor = world.join("Spinner")
    listener = world.join("Listener")
    item = world.server.item_service.default_item(actor, "wheel")
    world.server.item_service.add_item(item)
    runtime = world.server.item_runtime.runtimes["wheel"]
    release = asyncio.Event()

    async def sleep(_seconds):
        await release.wait()

    runtime.sleep = sleep
    world.transport.clear()
    for value in ["first", "second"]:
        runtime.schedule_result(
            actor,
            item,
            ItemUseResult(
                "spinning",
                "spinning",
                delayed_self_message=value,
                delayed_others_message=value,
            ),
        )
    assert len(runtime.tasks) == 2
    release.set()
    await asyncio.gather(*tuple(runtime.tasks))
    await asyncio.sleep(0)
    assert [
        packet.message
        for packet in world.transport.packets_of_type(actor, BroadcastChatMessagePacket)
    ] == ["first", "second"]
    assert [
        packet.message
        for packet in world.transport.packets_of_type(
            listener, BroadcastChatMessagePacket
        )
    ] == ["first", "second"]
    assert not runtime.tasks
