"""Committed inventory changes publish safely while other operations overlap."""

from __future__ import annotations

import asyncio
import json

from app.inventory import InventoryPlan
from app.models import ItemRemovePacket, ItemUpsertPacket

from .conftest import World
from .test_consume_item_rule import consume, gate, setup
from .test_item_rules import chat, place, rule, say, use


def held_cleanup(world: World):
    """Hold the first item cleanup open until released; count every cleanup."""
    runtime = world.server.item_runtime
    release = asyncio.Event()
    cleaned: list[str] = []
    original = runtime.release_resources

    async def slow(item):
        cleaned.append(item.id)
        if len(cleaned) == 1:
            await release.wait()
        await original(item)

    runtime.release_resources = slow  # type: ignore[method-assign]
    return release, cleaned


async def started(cleaned: list[str]) -> None:
    while not cleaned:
        await asyncio.sleep(0)


def seen(world: World, client, item_id: str) -> list[str]:
    """What the client was told about one item, in order."""
    told = []
    for packet in world.transport.packets_to(client):
        if isinstance(packet, ItemUpsertPacket) and packet.item.id == item_id:
            told.append(f"upsert {packet.item.quantity}")
        elif isinstance(packet, ItemRemovePacket) and packet.itemId == item_id:
            told.append("remove")
    return told


def purchase(world: World, issuer, player, source):
    """Pay 2 (retiring the smaller stack) and receive a soda, as one plan."""
    soda = place(world, issuer)
    soda.title = "Soda"
    inventory = world.server.item_runtime.inventory
    plan = InventoryPlan()
    paid = {"match": "source", "source": source.id}
    assert inventory.plan_take(plan, player, issuer.user_id, paid, 2) is None
    assert (
        inventory.plan_issue(
            plan, soda.id, player, issuer.user_id, "inventory", 1, soda
        )
        is None
    )
    (bought,) = plan.added
    return plan, bought


async def test_an_item_removed_before_its_creation_publishes_never_reappears(
    world: World,
):
    issuer, player, source, (small, large), _ = setup(world)
    release, cleaned = held_cleanup(world)
    plan, bought = purchase(world, issuer, player, source)
    buying = asyncio.create_task(world.server.item_runtime.inventory.apply(plan))
    await started(cleaned)

    # The soda is committed: it can be deleted before its purchase publishes it.
    await world.server._handle_message(
        player, json.dumps({"type": "item_delete", "itemId": bought.id})
    )
    release.set()
    assert await buying is None
    assert seen(world, player, bought.id) == ["remove"]
    assert bought.id not in world.server.item_service.items
    assert cleaned.count(small.id) == 1 and cleaned.count(bought.id) == 1


async def test_a_canceled_caller_still_finishes_a_committed_change(world: World):
    issuer, player, source, (small, large), _ = setup(world)
    release, cleaned = held_cleanup(world)
    plan, bought = purchase(world, issuer, player, source)
    buying = asyncio.create_task(
        world.server.item_runtime.inventory.apply(plan, notify=player)
    )
    await started(cleaned)
    buying.cancel()
    await asyncio.sleep(0)
    release.set()
    await asyncio.wait_for(world.server.item_runtime.inventory.drain(), 5)

    assert buying.cancelled()
    assert seen(world, player, small.id) == ["remove"]
    assert seen(world, player, bought.id) == ["upsert 1"]
    assert chat(world, player)[-1] == "You received Soda."
    assert cleaned == [small.id]


async def test_an_item_whose_own_rule_consumes_it_is_removed_once(world: World):
    owner = world.join("Owner", x=10, y=10)
    snack = place(world, owner)
    snack.title = "Snack"
    snack.carrierId = owner.id
    snack.params["rules"] = [
        rule(
            [
                {
                    "kind": "consume_item",
                    "args": {"match": "item", "item": snack.id, "quantity": 1},
                },
                say("Crunch.", "actor"),
            ],
            author=owner.user_id,
        )
    ]
    from app.item_rules.model import validate_rules

    snack.params["rules"] = validate_rules(snack.params["rules"])
    # Without the shielded publication, the firing and its cleanup wait on each other.
    await asyncio.wait_for(use(world, owner, snack), 5)
    await world.server.item_runtime.inventory.drain()
    assert snack.id not in world.server.item_service.items
    assert seen(world, owner, snack.id)[-1:] == ["remove"]
    assert seen(world, owner, snack.id).count("remove") == 1


async def test_restoring_the_world_waits_for_committed_publication(world: World):
    issuer, player, source, (small, large), _ = setup(world)
    release, cleaned = held_cleanup(world)
    plan, bought = purchase(world, issuer, player, source)
    runtime = world.server.item_runtime
    buying = asyncio.create_task(runtime.inventory.apply(plan))
    await started(cleaned)
    stopping = asyncio.create_task(runtime.shutdown())
    for _ in range(5):
        await asyncio.sleep(0)
    assert not stopping.done()

    release.set()
    await stopping
    # Everything the purchase committed reached clients before the old world stopped.
    assert seen(world, player, bought.id) == ["upsert 1"]
    assert await buying is None
    told = len(world.transport.packets_to(player))
    await asyncio.sleep(0)
    assert len(world.transport.packets_to(player)) == told


async def test_toll_and_tickets_stay_consistent_with_clients(world: World):
    issuer, player, source, (small, large), _ = setup(world)
    toll = gate(world, issuer, consume(4, source=source.id))
    await use(world, player, toll)
    assert seen(world, player, small.id) == ["remove"]
    assert seen(world, player, large.id) == ["upsert 1"]
