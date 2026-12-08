"""A widget switches on and off through a rule it starts with, not a setting."""

from __future__ import annotations

import json
from pathlib import Path

from app.item_service import ItemService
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


def record(item_id: str, params: dict) -> dict:
    return {
        "id": item_id,
        "type": "widget",
        "title": item_id,
        "x": 1,
        "y": 1,
        "z": 0,
        "createdBy": "owner",
        "createdAt": 1,
        "updatedAt": 1,
        "version": 3,
        "params": params,
    }


def test_saved_widgets_move_their_switching_into_a_rule(tmp_path: Path):
    own = {"id": "own", "when": {"kind": "used"}, "conditions": [], "actions": []}
    state_file = tmp_path / "items.json"
    state_file.write_text(
        json.dumps(
            [
                record(
                    "lamp",
                    {
                        "switchOnUse": True,
                        "useTextSelf": "You press {item}: {result}.",
                        "useTextOthers": "{actor} presses {item}.",
                        "rules": [own],
                    },
                ),
                record("old", {"useTextSelf": "You turn {result} {item}."}),
                record("ball", {"switchOnUse": False, "useTextSelf": "You shake it."}),
            ]
        ),
        encoding="utf-8",
    )
    items = ItemService(state_file=state_file).items

    lamp = items["lamp"]
    assert "switchOnUse" not in lamp.params
    assert [entry["id"] for entry in lamp.params["rules"]] == ["switch", "own"]
    says = [
        part["args"]["text"]
        for part in lamp.params["rules"][0]["actions"]
        if part["kind"] == "say"
    ]
    assert says == ["You press {item}: {result}.", "{actor} presses {item}."]
    assert lamp.params["useTextSelf"] == "" and lamp.params["useTextOthers"] == ""

    assert [entry["id"] for entry in items["old"].params["rules"]] == ["switch"]

    ball = items["ball"]
    assert "switchOnUse" not in ball.params and ball.params["rules"] == []
    assert ball.params["useTextSelf"] == "You shake it."
