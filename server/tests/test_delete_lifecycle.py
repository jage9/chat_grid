"""Delete removes an item at once through the shared inventory commit."""

from __future__ import annotations

import asyncio
import json

from app.models import ItemActionResultPacket, ItemRemovePacket

from .test_consume_item_rule import consume, gate, setup
from .test_item_rules import chat


async def test_a_deleted_item_is_gone_while_its_cleanup_runs(make_world, tmp_path):
    path = tmp_path / "items.json"
    world = make_world(state_file=path)
    issuer, player, source, (small, large), _ = setup(world)
    runtime = world.server.item_runtime
    toll = gate(world, issuer, consume(3, source=source.id))

    # Hold the deleted stack's cleanup open, so other handlers run during it.
    release = asyncio.Event()
    cleaned: list[str] = []
    original = runtime.release_resources

    async def slow_cleanup(item):
        cleaned.append(item.id)
        if len(cleaned) == 1:
            await release.wait()
        await original(item)

    runtime.release_resources = slow_cleanup
    deleting = asyncio.create_task(
        world.server._handle_message(
            player, json.dumps({"type": "item_delete", "itemId": large.id})
        )
    )
    while not cleaned:
        await asyncio.sleep(0)

    # The 3 units being deleted can't pay a toll or be picked up meanwhile.
    runtime.rules.fire("used", toll, player)
    await runtime.rules.settle()
    assert chat(world, player)[-1:] == [
        "Nothing was taken: this needs 3, and you have 2."
    ]
    await world.server._handle_message(
        player, json.dumps({"type": "item_pickup", "itemId": large.id})
    )
    refused = world.transport.packets_of_type(player, ItemActionResultPacket)[-1]
    assert not refused.ok and refused.message == "Item not found."

    release.set()
    await deleting
    deleted = world.transport.packets_of_type(player, ItemActionResultPacket)[-1]
    assert deleted.ok and deleted.message == "You deleted Ticket, 3 (widget)."
    assert cleaned == [large.id]
    assert [
        p.itemId for p in world.transport.packets_of_type(player, ItemRemovePacket)
    ] == [large.id]
    assert small.quantity == 2

    world.server._flush_state_save()
    assert large.id not in make_world(state_file=path).server.item_service.items
