"""Use firing-local Choose identities in the existing inventory actions."""

import asyncio

from .test_consume_item_rule import consume, gate, holding, setup
from .test_create_item_rule import held
from .test_exchange_rule import exchange, shop, sodas, tickets
from .test_item_rules import chat, place
from .test_rule_prompts import reply, start, view


def choose_from(source):
    return {"kind": "choose", "args": {"choices_from": source, "prompt": "Which one?"}}


def create(**args):
    return {"kind": "create_item", "args": args}


def answer(asked, contains):
    return next(row.action for row in view(asked).rows if contains in row.label)


async def test_choose_consumes_only_the_selected_stack_with_the_same_title(world):
    owner, actor, _, stacks, fake = setup(world)
    take = consume(1, match="selected")
    take["conditions"] = [holding("selected", "exactly", 3)]
    machine = gate(world, owner, choose_from("held"), take)
    asked = await start(world, actor, machine)
    await reply(world, actor, machine, asked, answer(asked, "3"))

    assert [item.quantity for item in stacks] == [2, 2]
    assert fake.quantity == 1


async def test_payment_requires_authority_even_when_the_player_selected_it(world):
    owner, actor, _, stacks, fake = setup(world)
    machine = gate(world, owner, choose_from("held"), consume(1, match="selected"))
    asked = await start(world, actor, machine)
    await reply(world, actor, machine, asked, answer(asked, "2"))
    assert [item.quantity for item in stacks] == [1, 3]
    asked = await start(world, actor, machine)
    # Select the unissued look-alike by the opaque answer sent with its row.
    picked = next(
        row.action
        for row in view(asked).rows
        if row.action.data["value"] == f"item:{fake.id}"
    )
    await reply(world, actor, machine, asked, picked)
    assert fake.id in world.server.items
    assert "Nothing was taken:" in chat(world, actor)[-1]


async def test_choose_product_pays_for_contained_stock(world):
    _, actor, soda, stacks, machine = shop(world)
    service = world.server.item_service
    soda.parentItemId = machine.id
    soda.stock = 1
    service.add_item(soda)
    stored = machine.params["rules"][0]["actions"][0]
    stored["args"]["product_from"] = "selected"
    machine.params["rules"][0]["actions"].insert(0, choose_from("contained"))
    asked = await start(world, actor, machine)
    await reply(world, actor, machine, asked, answer(asked, "Soda"))

    assert tickets(world, stacks) == 2
    assert soda.stock == 0
    assert [item.sourceId for item in sodas(world, soda)] == [soda.id]


async def test_selected_source_still_requires_copy_authority(world):
    owner, actor, _, _, _ = setup(world)
    foreign = place(world, actor, title="Foreign")
    foreign.title = "Foreign"
    foreign.carrierId = actor.id
    machine = gate(world, owner, choose_from("held"), create(source_from="selected"))
    asked = await start(world, actor, machine)
    await reply(world, actor, machine, asked, answer(asked, "Foreign"))

    assert not any(item.sourceId == foreign.id for item in held(world, actor))
    assert chat(world, actor)[-1].endswith(
        "the rule's author does not own the source item."
    )


async def test_choose_recipient_uses_the_current_connection_only(world):
    owner, actor, source, _, _ = setup(world)
    recipient = world.join("Recipient", x=22)
    machine = gate(
        world,
        owner,
        choose_from("online_users"),
        create(source=source.id, recipient="selected"),
    )
    asked = await start(world, actor, machine)
    await reply(world, actor, machine, asked, answer(asked, "Recipient"))
    assert [item.sourceId for item in held(world, recipient)] == [source.id]

    again = None

    async def reconnect(_):
        nonlocal again
        await world.server._disconnect_client(recipient)
        again = world.join("Recipient", user_id=recipient.user_id, x=22)

    world.server.item_runtime.rules.sleep = reconnect
    machine.params["rules"][0]["actions"].insert(
        1, {"kind": "wait", "args": {"seconds": 1}}
    )
    asked = await start(world, actor, machine)
    await reply(world, actor, machine, asked, answer(asked, "Recipient"))
    assert again is not None and again.id != recipient.id
    assert held(world, again) == []
    assert chat(world, actor)[-1].endswith(
        "the selected recipient is no longer available."
    )


async def test_moving_the_selected_payment_during_wait_leaves_exchange_unchanged(world):
    owner, actor, product, stacks, machine = shop(world)
    payment = stacks[0]
    sale = exchange(payment, product, price=1)
    sale["args"]["match"] = "selected"
    machine.params["rules"][0]["actions"] = [
        choose_from("held"),
        {"kind": "wait", "args": {"seconds": 1}},
        sale,
    ]

    async def drop_selected(_):
        payment.carrierId = None
        await asyncio.sleep(0)

    world.server.item_runtime.rules.sleep = drop_selected
    asked = await start(world, actor, machine)
    await reply(world, actor, machine, asked, answer(asked, "2"))

    assert [item.quantity for item in stacks] == [2, 3]
    assert sodas(world, product) == []
    assert chat(world, actor)[-1].endswith(
        "the selected payment item is no longer available."
    )
