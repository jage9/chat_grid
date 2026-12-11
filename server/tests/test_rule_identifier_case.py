"""Placeholder and variable names match whatever their capitals."""

from __future__ import annotations

from app.world_readouts import _world_issues
from .conftest import World
from .test_item_rules import chat, place, rule, say, use
from .test_item_rules_editor import Editor

PLAYER = [{"name": "Player", "valueType": "text", "initial": "Rock"}]


def set_to(name: str, value: str) -> dict:
    return {
        "kind": "set_variable",
        "args": {"name": name, "operation": "set", "value": value},
    }


async def test_placeholders_and_variable_names_ignore_capitals(world: World):
    owner = world.join("Owner", x=20, y=20)
    item = place(
        world,
        owner,
        ruleVariables=PLAYER,
        rules=[
            rule(
                [
                    say("{VAR:player} {Item} {ACTOR}"),
                    set_to("player", "{var:PLAYER} Paper"),
                    say("{var:Player}"),
                    {
                        "kind": "end_rule",
                        "conditions": [
                            {
                                "kind": "variable",
                                "negate": True,
                                "args": {
                                    "subject": "{var:PLAYER}",
                                    "value": "Rock Paper",
                                },
                            }
                        ],
                    },
                    say("compared"),
                ]
            )
        ],
    )
    await use(world, owner, item)
    # Values keep their own capitals; only the names are matched loosely.
    assert chat(world, owner)[-3:] == ["Rock widget Owner", "Rock Paper", "compared"]
    assert item.ruleState["vars"] == {"Player": "Rock Paper"}
    assert not [i for i in _world_issues(world.server) if "widget" in i]


async def test_names_differing_only_by_capitals_are_refused_and_reported(
    world: World,
):
    owner = world.join("Owner", x=20, y=20)
    item = place(world, owner, ruleVariables=PLAYER)
    editor = Editor(world, owner, item)
    await editor.open()
    await editor.variables()
    await editor.choose("Add variable")
    await editor.adjust("Type", "next")
    await editor.type_into("Name", "player")
    await editor.send(editor.view.back)
    refused = await editor.choose("Save variables")
    assert not refused.ok
    assert (
        refused.message
        == "Variables player and Player differ only by capitals. Rename one."
    )

    # A world saved before this keeps both, each with its value, and World issues names them.
    older = place(
        world,
        owner,
        ruleVariables=PLAYER
        + [{"name": "player", "valueType": "text", "initial": "Scissors"}],
        rules=[rule([say("{var:player} {var:Player}")])],
    )
    items = world.server.item_service
    items.restore_state(items.dump_state())
    older = items.items[older.id]
    issues = [i for i in _world_issues(world.server) if "capitals" in i]
    assert issues == [
        "widget: variables Player and player differ only by capitals. Rename one in Variables."
    ]
    await use(world, owner, older)
    assert chat(world, owner)[-1] == "Scissors Rock"


async def test_a_shown_variable_updates_by_any_capitals_under_its_own_name(
    world: World,
):
    import json

    from app.models import ItemActionResultPacket

    owner = world.join("Owner", x=20, y=20)
    shown = [
        {**PLAYER[0], "shown": True},
        {"name": "Hidden", "valueType": "text", "initial": ""},
    ]
    item = place(world, owner, ruleVariables=shown)

    async def edit(field: str, value: str):
        await world.server._handle_message(
            owner,
            json.dumps(
                {
                    "type": "item_update",
                    "itemId": item.id,
                    "fieldEdit": {
                        "field": field,
                        "operation": "set",
                        "value": value,
                        "expectedVersion": item.version,
                    },
                    "requestId": "var",
                }
            ),
        )
        return world.transport.last_packet_of_type(owner, ItemActionResultPacket)

    assert (await edit("var:PLAYER", "Paper")).ok
    assert item.ruleState["vars"] == {"Player": "Paper"}
    assert item.params["ruleVariables"][0]["initial"] == "Paper"
    # A hidden variable stays out of reach, however it is written.
    refused = await edit("var:hidden", "x")
    assert not refused.ok and "Hidden" not in item.ruleState["vars"]


def test_case_only_duplicates_are_refused_wherever_variables_are_saved(
    world: World,
):
    import pytest

    from app.item_type_handlers import get_item_type_handler

    owner = world.join("Owner", x=20, y=20)
    handler = get_item_type_handler("widget")
    item = place(world, owner, ruleVariables=PLAYER)
    pair = PLAYER + [{"name": "player", "valueType": "text", "initial": "Scissors"}]
    with pytest.raises(ValueError, match="differ only by capitals"):
        handler.validate_update(item, {**item.params, "ruleVariables": pair})
    # An item saved with such a pair keeps both values through an unrelated edit.
    older = place(world, owner, ruleVariables=pair)
    kept = handler.validate_update(older, {**older.params, "description": "Old"})
    assert [v["initial"] for v in kept["ruleVariables"]] == ["Rock", "Scissors"]
