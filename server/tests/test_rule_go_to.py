"""Labels and Go to: branches and loops within one rule's actions."""

from __future__ import annotations

import asyncio

import pytest

from app.item_rules import engine as engine_module
from app.item_rules.model import validate_rules
from app.models import ItemInteractionResultPacket
from app.world_readouts import _world_issues

from .conftest import World
from .test_item_rules import chat, place, rule, say, use
from .test_rule_prompts import choose, reply, start, view


def go_to(target: str, **extra) -> dict:
    return {"kind": "go_to", "args": {"target": target}, **extra}


def labelled(label: str, part: dict) -> dict:
    return {**part, "label": label}


def count_up() -> dict:
    return {
        "kind": "set_variable",
        "args": {"name": "count", "operation": "add", "value": "1"},
    }


def below(limit: int) -> dict:
    return {
        "kind": "variable",
        "args": {"name": "count", "comparison": "less", "value": str(limit)},
    }


COUNTER = [{"name": "count", "valueType": "number", "initial": 0}]


async def test_a_forward_go_to_skips_and_a_failed_condition_advances(world: World):
    owner = world.join("Owner", x=20, y=20)
    item = place(
        world,
        owner,
        ruleVariables=COUNTER,
        rules=[
            rule(
                [
                    # Count is 0, so this Go to's own condition fails and it is skipped.
                    go_to("end", conditions=[{**below(0)}]),
                    say("middle"),
                    go_to("end"),
                    say("skipped"),
                    labelled("end", say("end")),
                ]
            )
        ],
    )
    await use(world, owner, item)
    assert [
        line for line in chat(world, owner) if line in {"middle", "skipped", "end"}
    ] == [
        "middle",
        "end",
    ]


async def test_a_backward_go_to_loops_until_its_condition_fails(world: World):
    owner = world.join("Owner", x=20, y=20)
    item = place(
        world,
        owner,
        ruleVariables=COUNTER,
        rules=[
            rule(
                [
                    labelled("top", count_up()),
                    say("round {var:count}"),
                    go_to("top", conditions=[below(3)]),
                    say("done"),
                ]
            )
        ],
    )
    await use(world, owner, item)
    said = [line for line in chat(world, owner) if line.startswith(("round", "done"))]
    assert said == ["round 1", "round 2", "round 3", "done"]


async def test_end_rule_ends_a_loop(world: World):
    owner = world.join("Owner", x=20, y=20)
    item = place(
        world,
        owner,
        ruleVariables=COUNTER,
        rules=[
            rule(
                [
                    labelled("top", count_up()),
                    {
                        "kind": "end_rule",
                        "conditions": [{**below(2), "negate": True}],
                    },
                    go_to("top"),
                    say("never"),
                ]
            )
        ],
    )
    await use(world, owner, item)
    assert item.ruleState["vars"]["count"] == 2
    assert "never" not in chat(world, owner)


def test_labels_are_unique_within_a_rule_and_travel_with_their_action():
    with pytest.raises(ValueError, match="Label top is used twice"):
        validate_rules([rule([labelled("top", say("a")), labelled("Top", say("b"))])])
    stored = validate_rules([rule([say("a"), labelled("top", say("b"))])])
    assert stored[0]["actions"][1]["label"] == "top"
    # Reordering moves the label with its action; the target still finds it.
    stored[0]["actions"].reverse()
    assert validate_rules(stored)[0]["actions"][0]["label"] == "top"


async def test_a_missing_target_stops_safely_and_is_a_world_issue(world: World):
    owner = world.join("Owner", x=20, y=20)
    item = place(world, owner, rules=[rule([go_to("nowhere"), say("after")])])
    item.title = "Lamp"
    trace = await world.server.item_runtime.rules.run_rule(
        item, item.params["rules"][0], owner
    )
    assert trace[-1] == "Stopped at go to nowhere: no action is labelled nowhere."
    assert "after" not in chat(world, owner)
    assert (
        "Lamp, rule 1: Go to nowhere has no action with that label. Label an action or choose another."
        in _world_issues(world.server)
    )


async def test_a_runaway_loop_stops_at_the_unattended_budget(world: World, monkeypatch):
    monkeypatch.setattr(engine_module, "UNATTENDED_ACTIONS", 10)
    owner = world.join("Owner", x=20, y=20)

    async def instant(seconds: float) -> None:
        await asyncio.sleep(0)

    monkeypatch.setattr(world.server.item_runtime.rules, "sleep", instant)
    item = place(
        world,
        owner,
        rules=[
            rule(
                [
                    labelled("top", {"kind": "wait", "args": {"seconds": 1}}),
                    go_to("top"),
                ]
            )
        ],
    )
    trace = await world.server.item_runtime.rules.run_rule(
        item, item.params["rules"][0], owner
    )
    assert len(trace) == 11
    assert trace[-1] == (
        "Stopped: 10 actions ran without an answer. Check for a Go to that loops."
    )


async def test_check_lists_a_loop_once_without_running_it(world: World):
    owner = world.join("Owner", x=20, y=20)
    item = place(world, owner, rules=[rule([labelled("top", say("hi")), go_to("top")])])
    trace = await world.server.item_runtime.rules.run_rule(
        item, item.params["rules"][0], owner, dry_run=True
    )
    assert trace == [
        "top: say to everyone nearby: hi: would run.",
        "go to top: would jump to top.",
    ]
    assert "hi" not in chat(world, owner)


async def test_hi_lo_plays_rounds_past_the_budget_because_answers_reset_it(
    world: World, monkeypatch
):
    # Each round runs four actions, so four rounds pass a budget of ten.
    monkeypatch.setattr(engine_module, "UNATTENDED_ACTIONS", 10)
    owner = world.join("Owner", x=20, y=20)
    item = place(
        world,
        owner,
        ruleVariables=COUNTER,
        rules=[
            rule(
                [
                    labelled(
                        "round", choose("Higher or lower?", "Higher, Lower, Quit")
                    ),
                    {
                        "kind": "end_rule",
                        "conditions": [
                            {
                                "kind": "variable",
                                "args": {
                                    "operand": "value",
                                    "subject": "{result}",
                                    "value": "Quit",
                                },
                            }
                        ],
                    },
                    count_up(),
                    go_to("round"),
                ]
            )
        ],
    )
    asked = await start(world, owner, item)
    for answer in ("Higher", "Lower", "Higher", "Lower"):
        picked = next(r for r in view(asked).rows if r.label == answer)
        await reply(world, owner, item, asked, picked.action)
        asked = await next_question(world, owner)
    quit_row = next(r for r in view(asked).rows if r.label == "Quit")
    await reply(world, owner, item, asked, quit_row.action)
    await world.server.item_runtime.rules.settle()
    assert item.ruleState["vars"]["count"] == 4


async def next_question(world: World, actor) -> ItemInteractionResultPacket:
    for _ in range(100):
        asked = [
            p
            for p in world.transport.packets_of_type(actor, ItemInteractionResultPacket)
            if p.view is not None
        ]
        if asked:
            return asked[-1]
        await asyncio.sleep(0)
    raise AssertionError("no further question was asked")


async def test_an_edit_while_a_loop_waits_stops_the_firing(world: World):
    owner = world.join("Owner", x=20, y=20)
    item = place(
        world,
        owner,
        rules=[
            rule(
                [
                    labelled("top", {"kind": "wait", "args": {"seconds": 0.1}}),
                    go_to("top"),
                ]
            )
        ],
    )
    engine = world.server.item_runtime.rules
    firing = asyncio.create_task(
        engine.run_rule(item, item.params["rules"][0], owner, pause=lambda w: w)
    )
    await asyncio.sleep(0.15)
    item.params["rules"] = validate_rules(
        [rule([say("changed")], author=owner.user_id)]
    )
    trace = await asyncio.wait_for(firing, 2)
    assert trace[-1] == "Stopped: the rule was changed."


async def test_a_long_game_keeps_only_a_bounded_recent_trace(world: World, monkeypatch):
    monkeypatch.setattr(engine_module, "TRACE_LINES", 6)
    owner = world.join("Owner", x=20, y=20)
    item = place(
        world,
        owner,
        ruleVariables=COUNTER,
        rules=[
            rule(
                [
                    labelled("round", choose("Again?", "Yes, Quit")),
                    {
                        "kind": "end_rule",
                        "conditions": [
                            {
                                "kind": "variable",
                                "args": {
                                    "operand": "value",
                                    "subject": "{result}",
                                    "value": "Quit",
                                },
                            }
                        ],
                    },
                    count_up(),
                    go_to("round"),
                ]
            )
        ],
    )
    owner.rule_watch = item.id
    asked = await start(world, owner, item)
    for _ in range(8):
        picked = next(r for r in view(asked).rows if r.label == "Yes")
        await reply(world, owner, item, asked, picked.action)
        asked = await next_question(world, owner)
    quit_row = next(r for r in view(asked).rows if r.label == "Quit")
    await reply(world, owner, item, asked, quit_row.action)
    await world.server.item_runtime.rules.settle()
    trace = [line for line in chat(world, owner) if line.startswith("Rules, ")]
    # Eight rounds of four steps plus the last two: 34 lines, sent as the latest six.
    assert len(trace) == 7
    assert trace[0].endswith("28 earlier steps not shown.")
    assert trace[-1].endswith("Stopped at end the rule: the rule ended here.")
