"""Conditions on single actions, the Compare condition and End rule."""

from __future__ import annotations

from app.item_rules.kinds import actions as action_kinds
from app.item_rules.model import validate_rules

from .conftest import World
from .test_item_rules import chat, place, rule, say, use


def compare(value: str, comparison: str, to: str, **extra) -> dict:
    return {
        "kind": "compare",
        "args": {"value": value, "comparison": comparison, "to": to},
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
        "say to everyone nearby: high {result}: would run if {result} greater 5, checked when it runs."
        in trace
    )
    assert (
        "end the rule: would end the rule here if {result} equals 7.0, checked when it runs."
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
            "kind": "compare",
            "args": {
                "value": "{result}",
                "comparison": "equals",
                "to": "{actor}",
                "case_sensitive": False,
            },
            "negate": True,
        }
    ]
