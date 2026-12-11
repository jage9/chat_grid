"""The Exchange action: a price taken and a product given in one commit."""

from __future__ import annotations

from app.world_readouts import _world_issues

from .conftest import World
from .test_consume_item_rule import setup
from .test_create_item_rule import assert_acquisitions, held
from .test_item_rules import chat, place, rule, say, use


def exchange(source, product, price=3, quantity=1, destination="inventory") -> dict:
    return {
        "kind": "exchange",
        "args": {
            "match": "source",
            "source": source.id,
            "price": price,
            "product": product.id,
            "quantity": quantity,
            "destination": destination,
        },
    }


def shop(world: World, **exchange_args):
    """The ticket setup plus an issuer-owned Soda and a machine selling it."""
    issuer, player, source, stacks, fake = setup(world)
    soda = place(world, issuer)
    soda.title = "Soda"
    machine = place(
        world,
        issuer,
        rules=[
            rule(
                [exchange(source, soda, **exchange_args), say("Enjoy.", "actor")],
                author=issuer.user_id,
            )
        ],
    )
    machine.x, machine.y = 10, 10
    return issuer, player, soda, stacks, machine


def tickets(world: World, stacks) -> int:
    return sum(i.quantity for i in stacks if i.id in world.server.item_service.items)


def sodas(world: World, soda) -> list:
    return [
        i for i in world.server.item_service.items.values() if i.sourceId == soda.id
    ]


async def test_a_purchase_takes_the_price_and_gives_the_product(world: World):
    issuer, player, soda, stacks, machine = shop(world)
    await use(world, player, machine)
    assert tickets(world, stacks) == 2
    (bought,) = sodas(world, soda)
    assert bought.carrierId == player.id and bought.createdBy == player.user_id
    assert chat(world, player)[-3:] == [
        "You paid 3 Ticket.",
        "You received Soda.",
        "Enjoy.",
    ]
    assert_acquisitions(world, player, 1)


async def test_existing_exchange_reference_survives_containment(world: World):
    _, player, soda, stacks, machine = shop(world)
    service = world.server.item_service
    source = soda.model_copy(update={"parentItemId": machine.id})
    service.add_item(source)

    await use(world, player, machine)

    (bought,) = sodas(world, soda)
    assert bought.carrierId == player.id and bought.parentItemId is None
    assert tickets(world, stacks) == 2
    assert service.children(machine.id) == [source]


async def test_refusals_change_nothing_and_stop_the_rule(world: World):
    issuer, player, soda, stacks, machine = shop(world, price=6)
    await use(world, player, machine)
    assert (
        chat(world, player)[-1]
        == "Nothing was exchanged: this needs 6, and you have 5."
    )

    machine.params["rules"][0]["actions"][0]["args"]["price"] = 3
    issuer.permissions.discard("item.create")
    await use(world, player, machine)
    assert chat(world, player)[-1] == (
        "Nothing was exchanged: the rule's author may not create items."
    )
    issuer.permissions.add("item.create")

    world.server.item_service.remove_item(soda.id)
    assert any(
        "Exchange has no product" in line for line in _world_issues(world.server)
    )
    await use(world, player, machine)
    assert (
        chat(world, player)[-1]
        == "Nothing was exchanged: the product no longer exists."
    )

    assert tickets(world, stacks) == 5 and sodas(world, soda) == []
    assert "Enjoy." not in chat(world, player)
    assert_acquisitions(world, player, 0)


async def test_payment_frees_a_slot_and_the_owner_limit_counts_after_it(make_world):
    world = make_world(max_items_per_user=3)
    world.server.max_carried_items = 3
    # Hands hold two ticket stacks and a look-alike: full, and three owned items.
    issuer, player, soda, stacks, machine = shop(world, price=1)

    # Paying 1 empties nothing, so the soda would be a fourth owned item.
    await use(world, player, machine)
    assert chat(world, player)[-1] == (
        "Nothing was exchanged: the recipient would own more than 3 items."
    )
    assert tickets(world, stacks) == 5

    # Paying 2 retires the smaller stack: its slot and ownership go to the soda.
    machine.params["rules"][0]["actions"][0]["args"]["price"] = 2
    await use(world, player, machine)
    assert tickets(world, stacks) == 3
    assert [i.title for i in held(world, player) if i.title == "Soda"] == ["Soda"]
    assert_acquisitions(world, player, 1)


async def test_full_hands_overflow_to_the_ground_and_bad_squares_refuse(make_world):
    world = make_world(grid_size=41)
    world.server.max_carried_items = 3
    issuer, player, soda, stacks, machine = shop(world, price=1)
    await use(world, player, machine)
    (bought,) = sodas(world, soda)
    assert bought.carrierId is None and (bought.x, bought.y) == (player.x, player.y)
    assert (
        "Your hands are full, so 1 was set down at your feet."
        in chat(world, player)[-2]
    )

    # A product that can't fit on the machine's square takes no payment.
    sale = machine.params["rules"][0]["actions"][0]
    shelf_sale = {**sale, "args": {**sale["args"], "destination": "item_square"}}
    shelf = place(world, issuer, rules=[rule([shelf_sale], author=issuer.user_id)])
    shelf.x, shelf.y = 10, 10
    soda.endX = soda.x + 34
    before = tickets(world, stacks)
    await use(world, player, shelf)
    assert chat(world, player)[-1] == (
        "Nothing was exchanged: the item footprint does not fit at this position."
    )
    assert tickets(world, stacks) == before
    assert_acquisitions(world, player, 0)


async def test_overlapping_purchases_each_pay_for_what_they_get(world: World):
    issuer, player, soda, stacks, machine = shop(world)
    second = place(world, issuer, rules=[dict(machine.params["rules"][0], id="r2")])
    second.x, second.y = 10, 10
    engine = world.server.item_runtime.rules
    engine.fire("used", machine, player)
    engine.fire("used", second, player)
    await engine.settle()
    assert tickets(world, stacks) == 2 and len(sodas(world, soda)) == 1
    assert (
        chat(world, player).count(
            "Nothing was exchanged: this needs 3, and you have 2."
        )
        == 1
    )
