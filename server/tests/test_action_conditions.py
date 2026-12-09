"""Conditions on single actions, comparing written values and End rule."""

from __future__ import annotations

from app.item_rules.kinds import actions as action_kinds
from app.item_rules.model import validate_rules

from .conftest import World
from .test_item_rules import chat, place, rule, say, use


def compare(value: str, comparison: str, to: str, as_: str = "number", **extra):
    return {
        "kind": "variable",
        "args": {
            "operand": "value",
            "subject": value,
            "comparison": comparison,
            "value": to,
            "compare_as": as_,
        },
        **extra,
    }


def only_if(action: dict, *conditions: dict) -> dict:
    return {**action, "conditions": list(conditions)}


def roll() -> dict:
    return {"kind": "roll", "args": {"count": "1", "minimum": "1", "sides": "10"}}


async def test_actions_check_their_own_conditions_after_earlier_actions(
    world: World, monkeypatch
):
    owner = world.join("Owner", x=20, y=20)
    monkeypatch.setattr(action_kinds.random, "randint", lambda low, high: 7)
    item = place(
        world,
        owner,
        rules=[
            rule(
                [
                    roll(),
                    only_if(say("high {result}"), compare("{result}", "greater", "5")),
                    only_if(say("low"), compare("{result}", "less", "6")),
                    only_if({"kind": "end_rule"}, compare("{result}", "equals", "7.0")),
                    say("never"),
                ]
            )
        ],
    )
    world.transport.clear()
    await use(world, owner, item)
    assert chat(world, owner) == ["high 7"]

    # Check reads each action's conditions without running anything.
    engine = world.server.item_runtime.rules
    trace = await engine.run_rule(item, item.params["rules"][0], owner, dry_run=True)
    assert (
        "say to everyone nearby: high {result}: would run if {result} greater 5 as a number, checked when it runs."
        in trace
    )
    assert (
        "end the rule: would end the rule here if {result} equals 7.0 as a number, checked when it runs."
        in trace
    )


async def test_a_stateful_condition_counts_only_when_its_action_runs(world: World):
    owner = world.join("Owner", x=20, y=20)
    item = place(
        world,
        owner,
        ruleVariables=[{"name": "open", "valueType": "boolean", "initial": False}],
        rules=[
            rule(
                [
                    only_if(
                        say("first visit"),
                        {"kind": "once_per_actor", "args": {"period": "visit"}},
                        {
                            "kind": "variable",
                            "args": {
                                "name": "open",
                                "comparison": "equals",
                                "value": "on",
                            },
                        },
                    ),
                    say("always"),
                ]
            )
        ],
    )
    world.transport.clear()
    await use(world, owner, item)
    item.ruleState["vars"] = {"open": True}
    await use(world, owner, item)
    await use(world, owner, item)
    assert chat(world, owner) == ["always", "first visit", "always", "always"]


def test_old_actions_stay_as_they_were_and_conditions_are_bounded():
    plain = validate_rules([rule([say("hi")])])[0]
    assert plain["actions"] == [say("hi")]
    stored = validate_rules(
        [rule([only_if(say("hi"), compare("{result}", "equals", "1", negate=True))])]
    )[0]
    assert stored["actions"][0]["conditions"][0]["negate"] is True
    try:
        validate_rules([rule([only_if(say("hi"), *[compare("a", "equals", "a")] * 6)])])
    except ValueError as exc:
        assert str(exc) == "An action holds up to 5 conditions."
    else:
        raise AssertionError("six conditions were accepted")


async def test_author_adds_a_condition_to_one_action_in_the_editor(world: World):
    from .test_item_rules_editor import Editor

    owner = world.join("Owner", x=20, y=20)
    item = place(world, owner)
    editor = Editor(world, owner, item)
    await editor.open()
    await editor.choose("Add rule")
    await editor.choose("Add action")
    await editor.type_into("Text", "hello")
    added = await editor.choose("Add condition")
    assert added.message.startswith("Condition. Kind, ")
    kinds = await editor.choose("Kind")
    await editor.send(next(r for r in kinds.view.rows if r.label == "Compare").action)
    assert (await editor.adjust("Compare", "next")).message == "value"
    await editor.type_into("Value", "{result}")
    await editor.type_into("To", "{actor}")
    assert (await editor.adjust("Not", "next")).ok
    await editor.send(editor.view.back)
    assert editor.row("Only if").label == "Only if: not {result} equals {actor}"
    # Changing the action's kind keeps its conditions.
    kinds = await editor.choose("Kind")
    await editor.send(next(r for r in kinds.view.rows if r.label == "End rule").action)
    assert editor.row("Only if") is not None
    await editor.send(editor.view.back)
    saved = await editor.choose("Save rule")
    assert saved.message == (
        "Saved. When used, end the rule, only if not {result} equals {actor}."
    )
    assert item.params["rules"][0]["actions"][0]["conditions"] == [
        {
            "kind": "variable",
            "args": {
                "operand": "value",
                "name": "",
                "subject": "{result}",
                "comparison": "equals",
                "value": "{actor}",
                "compare_as": "text",
                "case_sensitive": True,
            },
            "negate": True,
        }
    ]


async def test_written_values_compare_as_the_chosen_type(world: World):
    owner = world.join("Owner", x=20, y=20)
    item = place(
        world,
        owner,
        ruleVariables=[
            {"name": "code", "valueType": "text", "initial": "001"},
            {"name": "yes", "valueType": "text", "initial": "no"},
        ],
        rules=[
            rule(
                [
                    only_if(say("number"), compare("{var:code}", "equals", "1")),
                    only_if(say("text"), compare("{var:code}", "equals", "1", "text")),
                    only_if(
                        say("written"), compare("{var:code}", "equals", "001", "text")
                    ),
                    # A written word is text, even when a variable has that name.
                    only_if(say("literal"), compare("yes", "equals", "yes", "text")),
                    only_if(
                        say("variable"),
                        {
                            "kind": "variable",
                            "args": {
                                "operand": "variable",
                                "name": "yes",
                                "value": "no",
                            },
                        },
                    ),
                    # Saved before Compare took values: a variable by name.
                    only_if(
                        say("saved"),
                        {"kind": "variable", "args": {"name": "yes", "value": "no"}},
                    ),
                    only_if(
                        say("missing"),
                        {"kind": "variable", "args": {"name": "gone", "value": ""}},
                    ),
                ]
            )
        ],
    )
    world.transport.clear()
    await use(world, owner, item)
    assert chat(world, owner) == ["number", "written", "literal", "variable", "saved"]


async def test_once_per_person_is_kept_apart_for_each_action_and_the_rule(
    world: World,
):
    owner = world.join("Owner", x=20, y=20)
    once = {"kind": "once_per_actor", "args": {"period": "ever"}}
    item = place(
        world,
        owner,
        rules=[
            rule(
                [only_if(say("a"), once), only_if(say("b"), once)],
                conditions=[{"kind": "once_per_actor", "args": {"period": "visit"}}],
            ),
            rule(
                [only_if(say("c"), {**once, "args": {"period": "visit"}}), say("d")],
                rule_id="r2",
            ),
        ],
    )
    world.transport.clear()
    await use(world, owner, item)
    assert chat(world, owner) == ["a", "b", "c", "d"]
    world.transport.clear()
    await use(world, owner, item)
    # The first rule's own turn is used; the second rule's action turn is too.
    assert chat(world, owner) == ["d"]
    assert set(item.ruleState["seen"]) == {"r1#0", "r1#1"}
    from .test_item_rules_editor import Editor

    # Changing the first rule's actions starts their memory over; its own turn stays.
    editor = Editor(world, owner, item)
    await editor.open()
    await editor.choose("1.")
    await editor.choose("Edit")
    await editor.choose("Add action")
    await editor.send(editor.view.back)
    await editor.choose("Save rule")
    assert "r1#0" not in item.ruleState.get("seen", {})
    assert (item.id, "r1") in owner.rule_visits
    world.transport.clear()
    await use(world, owner, item)
    assert chat(world, owner) == ["d"]
