"""Items offer and accept a use only when something actually happens."""

from __future__ import annotations

import json

from app.models import ItemActionResultPacket
from app.protocol_models.audio import ItemUseSoundPacket

from .conftest import World
from .test_item_rules import chat, place, rule, say


async def act(world: World, client, kind: str, item) -> ItemActionResultPacket:
    world.server.item_runtime.item_last_use_ms.clear()
    await world.server._handle_message(
        client, json.dumps({"type": kind, "itemId": item.id})
    )
    await world.server.item_runtime.rules.settle()
    return world.transport.last_packet_of_type(client, ItemActionResultPacket)


def offers(world: World, client, item) -> set[str]:
    return {a.id for a in world.server.item_runtime.available_actions(client, item)}


async def test_a_widget_without_a_used_rule_cannot_be_used(world: World):
    actor = world.join("Player", x=20, y=20)
    step = rule([say("Hi.")], when="stepped_on")
    for params in ({}, {"rules": [step]}):
        widget = place(world, actor, useSound="sounds/roll.ogg", **params)
        widget.x, widget.y = actor.x, actor.y
        assert "use" not in offers(world, actor, widget)
        world.transport.clear()
        result = await act(world, actor, "item_use", widget)
        assert not result.ok and result.message == "You cannot use this item."
        assert world.transport.packets_of_type(actor, ItemUseSoundPacket) == []
        assert widget.id not in world.server.item_runtime.item_last_use_ms


async def test_an_enabled_used_rule_makes_a_widget_usable_until_disabled(world: World):
    actor = world.join("Player", x=20, y=20)
    widget = place(world, actor, rules=[rule([say("Ding.", "actor")])])
    widget.x, widget.y = actor.x, actor.y
    assert "use" in offers(world, actor, widget)
    assert (await act(world, actor, "item_use", widget)).ok
    assert chat(world, actor)[-1] == "Ding."

    widget.params["rules"][0]["enabled"] = False
    assert "use" not in offers(world, actor, widget)
    assert not (await act(world, actor, "item_use", widget)).ok


async def test_secondary_use_needs_a_native_action_or_a_rule(world: World):
    actor = world.join("Player", x=20, y=20)
    plain = place(world, actor)
    plain.x, plain.y = actor.x, actor.y
    assert "secondary_use" not in offers(world, actor, plain)
    refused = await act(world, actor, "item_secondary_use", plain)
    assert not refused.ok and refused.message == "No secondary action available."

    bell = place(
        world,
        actor,
        rules=[rule([say("Dong.", "actor")], when="secondary_used")],
    )
    bell.x, bell.y = actor.x, actor.y
    assert "secondary_use" in offers(world, actor, bell)
    world.transport.clear()
    assert (await act(world, actor, "item_secondary_use", bell)).ok
    assert chat(world, actor) == ["Dong."]
