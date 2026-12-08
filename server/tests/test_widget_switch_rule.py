"""A widget switches on and off through a rule it starts with, not a setting."""

from __future__ import annotations

import json

from app.protocol_models.items import ItemUpsertPacket

from .conftest import World
from .test_item_rules import chat, place, rule, say, use


async def test_a_plain_widget_starts_without_rules(world: World):
    actor = world.join("Builder", x=20, y=20)
    widget = world.server.item_service.default_item(actor, "widget")
    world.server.item_service.add_item(widget)
    assert widget.params["rules"] == []
    world.transport.clear()
    await use(world, actor, widget)
    assert widget.params["enabled"] is True and chat(world, actor) == []


async def test_the_switch_preset_switches_through_its_rule(world: World):
    actor = world.join("Switcher", x=20, y=20)
    nearby = world.join("Near", x=21, y=20)
    await world.server._handle_message(
        actor,
        json.dumps({"type": "item_add", "itemType": "widget", "preset": "switch"}),
    )
    widget = next(
        item for item in world.server.items.values() if item.title == "Switch"
    )
    assert [entry["id"] for entry in widget.params["rules"]] == ["switch"]
    world.transport.clear()

    await use(world, actor, widget)
    assert widget.params["enabled"] is False
    # Others learn it is off, which stops its emitted sound for them.
    seen = world.transport.last_packet_of_type(nearby, ItemUpsertPacket)
    assert seen.item.id == widget.id and seen.item.params["enabled"] is False
    assert chat(world, actor) == ["You turn off Switch."]
    assert chat(world, nearby) == ["Switcher turns off Switch."]

    world.transport.clear()
    await use(world, actor, widget)
    assert widget.params["enabled"] is True
    assert chat(world, nearby) == ["Switcher turns on Switch."]


async def test_a_setting_condition_lets_rules_differ_by_state(world: World):
    actor = world.join("Switcher", x=20, y=20)
    lit = {"kind": "setting", "args": {"setting": "enabled", "state": "on"}}
    widget = place(
        world,
        actor,
        enabled=True,
        rules=[rule([say("Still lit.", "actor")], conditions=[lit])],
    )
    world.transport.clear()
    await use(world, actor, widget)
    widget.params["enabled"] = False
    await use(world, actor, widget)
    assert chat(world, actor) == ["Still lit."]
