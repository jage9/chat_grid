"""Large stackable rewards from Create item and Exchange: one stack, not one item per unit."""

from __future__ import annotations

from app.item_stacks import MAX_QUANTITY

from .conftest import World
from .test_create_item_rule import USER, assert_acquisitions, held, setup
from .test_exchange_rule import shop
from .test_item_rules import chat, use


def issued(world: World, source):
    return [
        i for i in world.server.item_service.items.values() if i.sourceId == source.id
    ]


async def test_a_hundred_tickets_arrive_as_one_stack_and_top_it_up(world: World):
    world.server.max_carried_items = 1
    issuer, ticket, dispenser = setup(world, quantity=100)
    ticket.stackable = True
    player = world.join("Player", permissions=USER, x=10, y=10)

    await use(world, player, dispenser)
    assert [i.quantity for i in held(world, player)] == [100]
    assert_acquisitions(world, player, 1)
    await use(world, player, dispenser)
    assert [i.quantity for i in held(world, player)] == [200]
    assert_acquisitions(world, player, 2)
    assert chat(world, player)[-1] == "You received 100 Ticket. You now have 200."

    # A stack that can't take 100 more leaves a new stack at the person's feet.
    held(world, player)[0].quantity = MAX_QUANTITY - 50
    await use(world, player, dispenser)
    loose = [i for i in issued(world, ticket) if i.carrierId is None]
    assert [i.quantity for i in loose] == [100] and len(issued(world, ticket)) == 2
    assert_acquisitions(world, player, 2)


async def test_a_large_batch_of_separate_items_is_refused_whole(world: World):
    issuer, ticket, dispenser = setup(world, quantity=100)
    ticket.stackable = False  # e.g. the author turned stacking off after authoring
    player = world.join("Player", permissions=USER, x=10, y=10)
    await use(world, player, dispenser)
    assert issued(world, ticket) == []
    assert chat(world, player)[-1] == (
        "Nothing was created: only a stackable source item can be given more than "
        "20 at a time."
    )
    assert_acquisitions(world, player, 0)


async def test_a_large_stack_can_be_bought_and_payment_is_kept_when_it_cannot(
    world: World,
):
    issuer, player, soda, stacks, machine = shop(world, quantity=100)
    soda.stackable = True
    await use(world, player, machine)
    assert [i.quantity for i in issued(world, soda)] == [100]
    assert_acquisitions(world, player, 1)
    assert (
        sum(i.quantity for i in stacks if i.id in world.server.item_service.items) == 2
    )

    soda.stackable = False
    machine.params["rules"][0]["actions"][0]["args"]["price"] = 2
    await use(world, player, machine)
    assert chat(world, player)[-1] == (
        "Nothing was exchanged: only a stackable product can be given more than "
        "20 at a time."
    )
    assert (
        sum(i.quantity for i in stacks if i.id in world.server.item_service.items) == 2
    )
    assert_acquisitions(world, player, 1)
