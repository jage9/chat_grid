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

    # Any trigger may take: picking up a toll token pays one ticket.
    # The player owns this one, so they may pick it up; its rule is still the issuer's.
    toll = gate(
        world,
        issuer,
        consume(1, source=source.id),
        say("Paid.", "actor"),
        when="picked_up",
    )
    toll.createdBy = player.user_id
    await world.server._handle_message(
        player, json.dumps({"type": "item_pickup", "itemId": toll.id})
    )
    assert world.transport.packets_of_type(player, ItemActionResultPacket)[-1].ok
    await world.server.item_runtime.rules.settle()
    assert chat(world, player)[-1] == "Paid." and large.quantity == 1

    world.server.item_service.save_state()
    # Still held, the stack waits for its holder's account across the restart.
    restored = make_world(state_file=path).server.item_service.all_items()
    assert next(i for i in restored if i.id == large.id).quantity == 1


async def test_consume_runs_from_stepping_on_and_hearing(world: World):
    from .test_item_rules import step

    issuer, player, source, (small, large), _ = setup(world)
    player.x, player.y = 20, 19
    mat = gate(
        world,
        issuer,
        consume(1, source=source.id),
        say("Toll paid.", "actor"),
        when="stepped_on",
    )
    mat.x, mat.y = 20, 20
    await step(world, player, 0, 1)
    assert chat(world, player)[-1] == "Toll paid."
    assert small.quantity + large.quantity == 4

    # A swear jar takes three tickets per word, then can't take more than are left.
    jar = gate(
        world,
        issuer,
        consume(3, source=source.id),
        say("Into the jar.", "actor"),
        when="heard",
    )
    jar.params["rules"][0]["when"]["args"] = {
        "where": "nearby",
        "match": "contains",
        "text": "drat",
        "case_sensitive": False,
    }
    jar.x, jar.y = player.x, player.y
    world.server.item_runtime.rules.items_changed()

    async def speak(message):
        await world.server._handle_message(
            player,
            json.dumps({"type": "chat_submit", "requestId": "c", "message": message}),
        )
        await world.server.item_runtime.rules.settle()

    await speak("drat")
    assert "Into the jar." in chat(world, player)
    remaining = [i for i in (small, large) if i.id in world.server.item_service.items]
    assert sum(i.quantity for i in remaining) == 1
    await speak("drat again")
    assert chat(world, player)[-1] == "Nothing was taken: this needs 3, and you have 1."
    assert sum(i.quantity for i in remaining) == 1


async def test_consume_without_a_person_stops_the_rule(world: World):
    issuer, player, source, (small, large), _ = setup(world)
    item = gate(world, issuer, consume(1, source=source.id), say("Paid.", "everyone"))
    say_nearby = gate(world, issuer, say("Anyone there?", "everyone"))
    engine = world.server.item_runtime.rules
    for gated in (say_nearby, item):
        engine.fire("used", gated, None)
    await engine.settle()
    # Ordinary actions still run without a person; the rest of the toll's rule does not.
    assert chat(world, player)[-1] == "Anyone there?"
    assert "Paid." not in chat(world, player)
    assert (small.quantity, large.quantity) == (2, 3)
