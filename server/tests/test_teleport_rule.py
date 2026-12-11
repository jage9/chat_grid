"""The Teleport action, the Teleporter preset built on it and saved teleporters."""

from __future__ import annotations

import json
from pathlib import Path

from app.item_rules.model import set_shown_variable, validate_rules
from app.item_service import ItemService
from app.models import BroadcastChatMessagePacket, Platform, TeleportTransitionPacket
from app.world_readouts import _world_issues

from .conftest import World, make_teleporter
from .test_item_presets import add, use
from .test_item_rules import place, rule, say, use as use_rule_item


async def test_random_coordinate_teleport_uses_a_signed_result(
    world: World, monkeypatch
):
    builder = world.join("Builder")
    world.server.platform_service.platforms["west"] = Platform(
        id="west", name="West", startX=-10, endX=-1, startY=0, endY=10, z=0
    )
    monkeypatch.setattr(
        "app.item_rules.kinds.actions.random.randint", lambda low, high: low
    )
    item = place(
        world,
        builder,
        rules=[
            rule(
                [
                    {"kind": "roll", "args": {"minimum": -10, "sides": -1}},
                    {"kind": "teleport", "args": {"destination": "{result}, 5, 0"}},
                    say("You teleport to {result}.", "actor"),
                ]
            )
        ],
    )

    await use_rule_item(world, builder, item)

    started = world.transport.packets_of_type(builder, TeleportTransitionPacket)[0]
    assert (started.x, started.y, started.z) == (-10, 5, 0)
    assert world.server.item_runtime.is_teleporting(builder)
    messages = world.transport.packets_of_type(builder, BroadcastChatMessagePacket)
    assert messages[-1].message == "You teleport to -10, 5, 0."


async def test_teleporter_preset_sends_the_user_and_tells_the_grid(world: World):
    builder = world.join("Builder", x=20, y=20)
    away = world.join("Away", x=39, y=39)
    item = world.server.items[
        (await add(world, builder, "widget", "teleporter")).itemId
    ]
    assert item.title == "Teleporter"
    set_shown_variable(item, "destination", "5, 6, 0")

    said = await use(world, builder, item.id)

    assert said == ["You teleport to 5, 6, 0."]
    assert world.server.item_runtime.is_teleporting(builder)
    assert world.transport.packets_of_type(builder, TeleportTransitionPacket)
    assert [
        packet.message
        for packet in world.transport.packets_of_type(away, BroadcastChatMessagePacket)
    ] == ["Builder teleports to 5, 6, 0."]


async def test_a_teleport_that_cannot_land_tells_the_user_and_ends_the_rule(
    world: World,
):
    builder = world.join("Builder", x=20, y=20)
    item = world.server.items[
        (await add(world, builder, "widget", "teleporter")).itemId
    ]
    set_shown_variable(item, "destination", "500, 500, 0")

    said = await use(world, builder, item.id)

    assert len(said) == 1 and "You teleport" not in said[0]
    assert not world.server.item_runtime.is_teleporting(builder)
    assert any(
        "Teleporter, rule 1:" in issue and "500, 500, 0" in issue
        for issue in _world_issues(world.server)
    )


def test_saved_teleporters_load_as_the_teleporter_preset(tmp_path: Path):
    record = {
        "id": "gate",
        "type": "teleporter",
        "title": "Gate",
        "x": 1,
        "y": 1,
        "z": 0,
        "createdBy": "owner",
        "createdAt": 1,
        "updatedAt": 1,
        "version": 3,
        "params": {
            "destination": "7, 8, 0",
            "useTextSelf": "You step through {item}.",
            "useTextOthers": "",
            "useTextScope": "nearby",
            "emitVolume": 40,
        },
    }
    state_file = tmp_path / "items.json"
    state_file.write_text(json.dumps([record]), encoding="utf-8")

    gate = ItemService(state_file=state_file).items["gate"]

    assert gate.type == "widget" and gate.title == "Gate"
    assert gate.params["ruleVariables"][0]["initial"] == "7, 8, 0"
    assert gate.params["emitVolume"] == 40
    assert "useTextSelf" not in gate.params
    # Old teleporters faded, and keep doing so.
    assert gate.params["rules"][0]["actions"][0]["args"]["style"] == "fade"
    teleport = gate.params["rules"][0]
    assert [
        (part["kind"], part["args"].get("text"), part["args"].get("where"))
        for part in teleport["actions"]
    ] == [
        ("teleport", None, None),
        ("say", "You step through {item}.", "nearby"),
        ("say", "{actor} teleports to {result}.", "grid"),
    ]


async def test_new_teleporters_travel_along_the_route_like_a_list_teleport(
    world: World,
):
    builder = world.join("Builder", x=20, y=20)
    item = world.server.items[
        (await add(world, builder, "widget", "teleporter")).itemId
    ]
    set_shown_variable(item, "destination", "20, 30, 0")

    await use(world, builder, item.id)

    start = world.transport.packets_of_type(builder, TeleportTransitionPacket)[0]
    # Ten squares at twenty squares a second, as list teleports travel.
    assert (start.style, start.durationMs) == ("travel", 500)


def test_world_issues_check_destinations_their_variables_resolve(world: World):
    builder = world.join("Builder", x=20, y=20)
    item = make_teleporter(world.server, builder, "somewhere")
    item.title = "Gate"
    world.server.item_service.add_item(item)
    later = make_teleporter(world.server, builder)
    later.title = "Later"
    later.params["rules"][0]["actions"][0]["args"]["destination"] = "{result}"
    world.server.item_service.add_item(later)

    issues = [i for i in _world_issues(world.server) if "rule 1" in i]

    # A variable that reads as bad coordinates is reported; {result} is known only at run time.
    assert issues == [
        "Gate, rule 1: the teleport destination somewhere is not x, y, z."
    ]


def test_a_new_teleport_action_travels_and_a_saved_fade_stays():
    new, saved = validate_rules(
        [
            {"id": "a", "when": {"kind": "used"}, "actions": [{"kind": "teleport"}]},
            {
                "id": "b",
                "when": {"kind": "used"},
                "actions": [{"kind": "teleport", "args": {"style": "fade"}}],
            },
        ]
    )

    assert new["actions"][0]["args"]["style"] == "travel"
    assert saved["actions"][0]["args"]["style"] == "fade"
