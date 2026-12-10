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
    issues = [i for i in _world_issues(world.server) if "capitals" in i]
    assert issues == [
        "widget: variables Player and player differ only by capitals. Rename one in Variables."
    ]
    await use(world, owner, older)
    assert chat(world, owner)[-1] == "Scissors Rock"
