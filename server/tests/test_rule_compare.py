"""Compare: two equal operands, each a literal, a variable or a firing value."""

from __future__ import annotations

import pytest

from app.item_rules.registry import RULE_KINDS
from app.legacy_items import upgrade_legacy_item
from app.protocol_models.items import PersistedWorldItem
from app.world_readouts import _world_issues
from .conftest import World
from .test_item_rules import chat, place, rule, say, use

VARIABLES = [
    {"name": "player", "valueType": "text", "initial": "Rock"},
    {"name": "n", "valueType": "number", "initial": 1},
    {"name": "lit", "valueType": "boolean", "initial": True},
    {
        "name": "mood",
        "valueType": "list",
        "options": ["calm", "wary"],
        "initial": "wary",
    },
]


def pick(choice: str) -> dict:
    return {"kind": "pick_random", "args": {"choices": choice, "mode": "sequential"}}


def compare(subject: str, value: str, comparison="equals", **extra) -> dict:
    args = {"subject": subject, "value": value, "comparison": comparison, **extra}
    return {"kind": "variable", "args": args}


@pytest.mark.parametrize(
    "condition, passes",
    [
        # Rock Paper Scissors: a variable against the firing's result, either way round.
        (compare("{var:player}", "{result}"), True),
        (compare("{result}", "{VAR:Player}"), True),
        (compare("{result}", "Rock"), True),
        (compare("{result}", "rock"), False),
        (compare("{result}", "rock", case_sensitive=False), True),
        # Without a declared type, text compares as written and order compares numbers.
        (compare("001", "1"), False),
        (compare("001", "1", compare_as="number"), True),
        (compare("2", "10", "less"), True),
        (compare("2", "10", "less", compare_as="text"), False),
        # A declared variable lends its type to the other side.
        (compare("{var:n}", "001"), True),
        (compare("001", "{var:n}"), True),
        (compare("{var:lit}", "on"), True),
        (compare("off", "{var:lit}"), False),
        (compare("{var:mood}", "wary"), True),
        (compare("{var:player}", "Ro", "starts_with"), True),
        # A reference to a variable that isn't declared never matches.
        (compare("{var:nope}", "{var:nope}"), False),
        # Embedded in longer text it is just as undeclared, on either side.
        (compare("Score: {var:nope}", "Score: "), False),
        (compare("Rock", "Rock{VAR:Nope}"), False),
        (compare("{var:player} {var:nope}", "Rock "), False),
        (compare("{var:player} {var:n}", "Rock 1"), True),
        (compare("x {var:nope}", "x {var:nope}"), False),
        (compare("x {var:nope}", "x {var:nope}", "contains"), False),
        ({**compare("{result}", "Rock"), "negate": True}, False),
    ],
)
async def test_compare_operands(world: World, condition, passes):
    owner = world.join("Owner", x=20, y=20)
    item = place(
        world,
        owner,
        ruleVariables=VARIABLES,
        rules=[
            rule(
                [
                    pick("Rock"),
                    {**say("matched"), "conditions": [condition]},
                ]
            )
        ],
    )
    await use(world, owner, item)
    assert ("matched" in chat(world, owner)) is passes


async def test_unknown_references_are_world_issues(world: World):
    owner = world.join("Owner", x=20, y=20)
    place(
        world,
        owner,
        ruleVariables=VARIABLES,
        rules=[rule([say("x")], conditions=[compare("{var:player}", "{var:score}")])],
    )
    assert "widget, rule 1: variable 'score' is not declared." in _world_issues(
        world.server
    )


def test_both_operands_offer_the_same_inserts():
    fields = {f["id"]: f for f in RULE_KINDS["variable"].fields}
    assert fields["subject"]["label"] == "Compare" and fields["value"]["label"] == "To"
    assert fields["subject"]["variables"] and fields["value"]["variables"]
    assert fields["compare_as"]["options"] == ["automatic", "text", "number"]
    assert "operand" not in fields and "name" not in fields


def test_saved_variable_and_value_modes_convert(world: World):
    owner = world.join("Owner", x=20, y=20)
    item = world.server.item_service.default_item(owner, "widget")
    old_variable = {
        "kind": "variable",
        "args": {
            "operand": "variable",
            "name": "n",
            "comparison": "less",
            "value": "5",
        },
    }
    oldest = {"kind": "variable", "args": {"name": "player", "value": "Rock"}}
    old_value = {
        "kind": "variable",
        "args": {
            "operand": "value",
            "subject": "{result}",
            "value": "1",
            "compare_as": "number",
        },
    }
    record = PersistedWorldItem.model_validate(
        {
            **item.model_dump(),
            "params": {
                **item.params,
                "ruleVariables": VARIABLES,
                "rules": [
                    {
                        **rule([{**say("x"), "conditions": [old_value]}]),
                        "conditions": [old_variable, oldest],
                        "authorId": owner.user_id,
                    }
                ],
            },
        }
    )
    upgraded = upgrade_legacy_item(record).params["rules"][0]
    assert [c["args"] for c in upgraded["conditions"]] == [
        {
            "subject": "{var:n}",
            "comparison": "less",
            "value": "5",
            "compare_as": "automatic",
            "case_sensitive": True,
        },
        {
            "subject": "{var:player}",
            "comparison": "equals",
            "value": "Rock",
            "compare_as": "automatic",
            "case_sensitive": True,
        },
    ]
    assert upgraded["actions"][0]["conditions"][0]["args"] == {
        "subject": "{result}",
        "comparison": "equals",
        "value": "1",
        "compare_as": "number",
        "case_sensitive": True,
    }
