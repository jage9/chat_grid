"""Finite contained stock commits together with issued units and Exchange payment."""

import pytest

from app.inventory import InventoryPlan, STALE
from app.auth_service import DEFAULT_ROLE_PERMISSIONS

from .test_create_item_rule import setup as dispenser_setup, held
from .test_exchange_rule import shop, tickets, sodas
from .test_inventory import piano_dispenser
from .test_item_rules import chat, place, use

USER = DEFAULT_ROLE_PERMISSIONS["user"]


def contain(world, source, parent, stock):
    """Put an existing source inside its machine without changing its identity."""
    source.parentItemId = parent.id
    source.stock = stock
    world.server.item_service.add_item(source)
    return source


@pytest.mark.parametrize("stock,remaining", [(None, None), (5, 1)])
async def test_multiple_units_and_stack_merges_reserve_the_actual_units(
    world, stock, remaining
):
    _, source, machine = dispenser_setup(world, quantity=2)
    source.stackable = True
    contain(world, source, machine, stock)
    player = world.join("Player", permissions=USER, x=10, y=10)
    await use(world, player, machine)
    await use(world, player, machine)
    [reward] = held(world, player)
    assert reward.quantity == 4 and reward.sourceId == source.id
    assert reward.stock is None
    assert source.quantity == 1 and source.stock == remaining
    assert world.server.item_service.find_item(source.id) is source


async def test_ground_overflow_spends_stock_and_depleted_source_can_be_replenished(
    world,
):
    _, source, machine = dispenser_setup(world, quantity=2)
    contain(world, source, machine, 2)
    world.server.max_carried_items = 1
    player = world.join("Player", permissions=USER, x=10, y=10)
    await use(world, player, machine)
    rewards = [
        item
        for item in world.server.item_service.items.values()
        if item.sourceId == source.id
    ]
    assert len(rewards) == 2
    assert sum(item.carrierId == player.id for item in rewards) == 1
    assert source.stock == 0
    await use(world, player, machine)
    assert "stock" in chat(world, player)[-1]
    assert (
        len(
            [
                item
                for item in world.server.item_service.items.values()
                if item.sourceId == source.id
            ]
        )
        == 2
    )
    source.stock = 2
    await use(world, player, machine)
    assert source.stock == 0
    assert (
        len(
            [
                item
                for item in world.server.item_service.items.values()
                if item.sourceId == source.id
            ]
        )
        == 4
    )


async def test_insufficient_exchange_stock_never_takes_payment(world):
    _, player, source, payment, machine = shop(world, quantity=2)
    contain(world, source, machine, 1)
    await use(world, player, machine)
    assert tickets(world, payment) == 5
    assert source.stock == 1 and sodas(world, source) == []
    assert "stock" in chat(world, player)[-1]
    assert "Enjoy." not in chat(world, player)


async def test_insufficient_payment_does_not_reserve_stock(world):
    _, player, source, payment, machine = shop(world, price=6)
    contain(world, source, machine, 1)
    await use(world, player, machine)
    assert source.stock == 1 and tickets(world, payment) == 5
    assert sodas(world, source) == []
    assert "you have 5" in chat(world, player)[-1]


async def test_simultaneous_purchases_cannot_spend_the_same_stock(world):
    issuer, player, source, payment, machine = shop(world, price=1)
    contain(world, source, machine, 1)
    second = place(world, issuer, rules=[dict(machine.params["rules"][0], id="second")])
    second.x, second.y = 10, 10
    engine = world.server.item_runtime.rules
    engine.fire("used", machine, player)
    engine.fire("used", second, player)
    await engine.settle()
    assert source.stock == 0
    assert tickets(world, payment) == 4 and len(sodas(world, source)) == 1
    assert len([line for line in chat(world, player) if "stock" in line]) == 1


async def test_bad_placement_keeps_stock_and_payment(make_world):
    world = make_world(grid_size=41)
    _, player, source, payment, machine = shop(world, destination="item_square")
    contain(world, source, machine, 2)
    source.endX = source.x + 34
    await use(world, player, machine)
    assert source.stock == 2 and tickets(world, payment) == 5
    assert sodas(world, source) == []
    assert "footprint" in chat(world, player)[-1]


async def test_resource_staging_failure_keeps_stock_and_discards_staged_recordings(
    world,
):
    source, machine = piano_dispenser(world, quantity=3)
    contain(world, source, machine, 3)
    player = world.join("Player", permissions=USER, x=10, y=10)
    recordings = world.server.item_runtime.runtimes["piano"].recordings
    save = recordings.save
    calls = 0

    def fail_second():
        nonlocal calls
        calls += 1
        return calls != 2 and save()

    recordings.save = fail_second
    await use(world, player, machine)
    assert source.stock == 3 and held(world, player) == []
    assert set(recordings.songs) == {"tune"}
    assert "recording" in chat(world, player)[-1]


async def test_stock_snapshot_rejects_stale_plans_without_taking_payment(world):
    issuer, player, source, payment, machine = shop(world, price=1)
    contain(world, source, machine, 2)
    inventory = world.server.item_runtime.inventory
    plan = InventoryPlan()
    payment_source = payment[0].sourceId
    assert (
        inventory.plan_take(
            plan,
            player,
            issuer.user_id,
            {"match": "source", "source": payment_source},
            1,
        )
        is None
    )
    assert (
        inventory.plan_issue(
            plan, source.id, player, issuer.user_id, "inventory", 1, machine
        )
        is None
    )
    source.stock = 1
    assert await inventory.apply(plan) == STALE
    assert source.stock == 1 and tickets(world, payment) == 5
    assert sodas(world, source) == []


async def test_reservations_accumulate_within_one_plan_and_survive_source_movement(
    world,
):
    issuer, source, machine = dispenser_setup(world, quantity=1)
    contain(world, source, machine, 3)
    player = world.join("Player", permissions=USER, x=10, y=10)
    inventory = world.server.item_runtime.inventory
    plan = InventoryPlan()
    assert (
        inventory.plan_issue(
            plan, source.id, player, issuer.user_id, "inventory", 2, machine
        )
        is None
    )
    assert (
        inventory.plan_issue(
            plan, source.id, player, issuer.user_id, "inventory", 1, machine
        )
        is None
    )
    assert await inventory.apply(plan) is None
    assert source.stock == 0 and len(held(world, player)) == 3
    assert await inventory.move(issuer, source, destination="ground") is None
    assert source.stock == 0
    await use(world, player, machine)
    assert len(held(world, player)) == 4 and source.stock == 0
    assert await inventory.move(issuer, source, machine) is None
    await use(world, player, machine)
    assert len(held(world, player)) == 4 and "stock" in chat(world, player)[-1]
