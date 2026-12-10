"""Holding counts and Source matching, and the Consume item action."""

from __future__ import annotations

import json

from app.auth_service import DEFAULT_ROLE_PERMISSIONS
from app.item_protection import set_lock
from app.models import ItemActionResultPacket

from .conftest import World
from .test_item_rules import chat, place, rule, say, use

USER = DEFAULT_ROLE_PERMISSIONS["user"]


def holding(
    match: str, comparison="at_least", count=1, negate=False, **match_args
) -> dict:
    part = {
        "kind": "holding",
        "args": {
            "match": match,
            "comparison": comparison,
            "count": count,
            **match_args,
        },
    }
    return {**part, "negate": True} if negate else part


def consume(quantity: int, match="source", **match_args) -> dict:
    return {
        "kind": "consume_item",
        "args": {"match": match, "quantity": quantity, **match_args},
    }


def setup(world: World):
    """An issuer's ticket source, and a player holding two separate stacks of its copies."""
    issuer = world.join("Issuer", permissions=USER | {"item.rules"}, x=3, y=3)
    player = world.join("Player", permissions=USER, x=10, y=10)
    source = place(world, issuer, title="Ticket")
    stacks = []
    for quantity, punched in ((2, False), (3, True)):
        copy = place(world, player, title="Ticket")
        copy.title, copy.stackable, copy.quantity = "Ticket", True, quantity
        copy.sourceId, copy.carrierId = source.id, player.id
        copy.ruleState = {"vars": {"punched": punched}}
        set_lock(copy, "lockDuplicate", True, (str(issuer.user_id), "Issuer"))
        stacks.append(copy)
    # A look-alike the player made: right tag and title, but not issued.
    fake = place(world, player, title="Ticket", tags="ticket")
    fake.carrierId = player.id
    return issuer, player, source, stacks, fake


def gate(world: World, issuer, *parts, when="used", conditions=()):
    item = place(
        world,
        issuer,
        rules=[
            rule(list(parts), when=when, conditions=conditions, author=issuer.user_id)
        ],
    )
    item.x, item.y = 10, 10
    return item


async def test_holding_counts_units_and_matches_genuine_sources(world: World):
    issuer, player, source, stacks, fake = setup(world)
    checks = {
        "five issued": holding("source", count=5, source=source.id),
        "exactly five": holding("source", "exactly", 5, source=source.id),
        "at most four": holding("source", "at_most", 4, source=source.id),
        "six issued": holding("source", count=6, source=source.id),
        "a ticket tag": holding("tag", value="ticket"),
        "the fake": holding("item", item=fake.id),
        "not the fake": holding("item", item=fake.id, negate=True),
        "three things": holding("any", "exactly", 6),
    }
    for name, condition in checks.items():
        await use(
            world,
            player,
            gate(world, issuer, say(name, "actor"), conditions=[condition]),
        )
    heard = [line for line in chat(world, player) if line in checks]
    assert heard == [
        "five issued",
        "exactly five",
        "a ticket tag",
        "the fake",
        "three things",
    ]


async def test_consume_takes_units_all_or_nothing(make_world, tmp_path):
    path = tmp_path / "items.json"
    world = make_world(state_file=path)
    issuer, player, source, (small, large), fake = setup(world)
    turnstile = gate(
        world, issuer, consume(3, source=source.id), say("Welcome.", "actor")
    )

    # Smaller stacks go first: the stack of 2 is used up, the 3 drops to 2.
    await use(world, player, turnstile)
    assert small.id not in world.server.item_service.items and large.quantity == 2
    assert chat(world, player)[-1] == "Welcome."

    # Not enough: nothing is taken and the rule stops.
    await use(world, player, turnstile)
    assert large.quantity == 2
    assert chat(world, player)[-1] == "Nothing was taken: this needs 3, and you have 2."

    # The player's own look-alike can't pay for the issuer's rule.
    tagged = gate(world, issuer, consume(3, "any"), say("Welcome.", "actor"))
    await use(world, player, tagged)
    assert chat(world, player)[-1] == (
        "Nothing was taken: this needs 3, and 2 of yours can be used here."
    )
    assert fake.id in world.server.item_service.items and large.quantity == 2

    # Only a deliberate use or action may take anything.
    # The player owns this one, so they may pick it up; its rule is still the issuer's.
    trap = gate(world, issuer, consume(1, source=source.id), when="picked_up")
    trap.createdBy = player.user_id
    await world.server._handle_message(
        player, json.dumps({"type": "item_pickup", "itemId": trap.id})
    )
    assert world.transport.packets_of_type(player, ItemActionResultPacket)[-1].ok
    await world.server.item_runtime.rules.settle()
    assert chat(world, player)[-1].startswith(
        "Nothing was taken: items are only taken when"
    )
    assert large.quantity == 2

    world.server.item_service.save_state()
    assert make_world(state_file=path).server.item_service.items[large.id].quantity == 2
