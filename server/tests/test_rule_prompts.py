"""Choose and Ask: a rule asks the person who caused it and waits for one answer."""

from __future__ import annotations

import asyncio
import json

from app.models import ItemInteractionResultPacket, ItemInteractionView
from app.protocol_models.items import ItemSessionClosedPacket

from .conftest import World
from .test_item_rules import chat, place, rule, say, step


def choose(prompt: str, choices: str, default: str = "") -> dict:
    return {
        "kind": "choose",
        "args": {"prompt": prompt, "choices": choices, "default": default},
    }


def ask(prompt: str, answer: str = "text", **limits) -> dict:
    return {"kind": "ask", "args": {"prompt": prompt, "answer": answer, **limits}}


def view(asked: ItemInteractionResultPacket) -> ItemInteractionView:
    assert asked.view is not None
    return asked.view


async def start(world: World, actor, item) -> ItemInteractionResultPacket:
    """Use the item and return the question it puts to `actor`."""
    world.transport.clear()
    world.server.item_runtime.item_last_use_ms.clear()
    await world.server._handle_message(
        actor, json.dumps({"type": "item_use", "itemId": item.id})
    )
    for _ in range(50):
        asked = [
            p
            for p in world.transport.packets_of_type(actor, ItemInteractionResultPacket)
            if p.view is not None
        ]
        if asked:
            return asked[-1]
        await asyncio.sleep(0)
    raise AssertionError("no question was asked")


async def reply(world: World, actor, item, asked, action, value=None):
    world.transport.clear()
    await world.server._handle_message(
        actor,
        json.dumps(
            {
                "type": "item_interaction",
                "itemId": item.id,
                "sessionId": asked.sessionId,
                "requestId": "q",
                "action": action.model_dump(),
                "value": value,
            }
        ),
    )
    result = world.transport.last_packet_of_type(actor, ItemInteractionResultPacket)
    if result.close and not world.server.item_runtime.rules.prompts._open:
        # Every question is closed, so the firings can finish.
        await world.server.item_runtime.rules.settle()
    return result


async def test_choose_offers_rendered_choices_and_reads_the_answer(world: World):
    owner = world.join("Owner", x=20, y=20)
    item = place(
        world,
        owner,
        ruleVariables=[
            {
                "name": "doors",
                "valueType": "text",
                "initial": 'red, "blue, green", gold',
            }
        ],
        rules=[
            rule(
                [
                    choose("Which door, {actor}?", "{var:doors}", default="gold"),
                    say("{actor} chose {result}", "actor"),
                ]
            )
        ],
    )
    asked = await start(world, owner, item)
    assert view(asked).title == "Which door, Owner?"
    assert [r.label for r in view(asked).rows] == ["red", "blue, green", "gold"]
    assert view(asked).focus == view(asked).rows[2].id
    answered = await reply(world, owner, item, asked, view(asked).rows[1].action)
    assert answered.ok and answered.close
    assert chat(world, owner) == ["Owner chose blue, green"]
    # The answer is spent; replaying it is refused and runs nothing.
    again = await reply(world, owner, item, asked, view(asked).rows[0].action)
    assert not again.ok and chat(world, owner) == []


async def test_ask_number_checks_limits_and_step(world: World):
    owner = world.join("Owner", x=20, y=20)
    item = place(
        world,
        owner,
        rules=[
            rule(
                [
                    ask("Guess", "number", minimum="-5", maximum="5", step="0.5"),
                    say("{result}", "actor"),
                ]
            )
        ],
    )
    asked = await start(world, owner, item)
    assert view(asked).kind == "text" and view(asked).value == ""
    for typed, refusal in [
        ("lots", "Enter a number."),
        ("7", "Enter a number from -5 to 5."),
        ("1.25", "Enter a number in steps of 0.5 from -5."),
    ]:
        refused = await reply(world, owner, item, asked, view(asked).submit, typed)
        assert (refused.ok, refused.message) == (False, refusal)
    accepted = await reply(world, owner, item, asked, view(asked).submit, "-2.5")
    assert accepted.ok and chat(world, owner) == ["-2.5"]


async def test_ask_text_length_and_each_person_gets_their_own_answer(world: World):
    owner = world.join("Owner", x=20, y=20)
    guest = world.join("Guest", x=20, y=20)
    item = place(
        world,
        owner,
        rules=[
            rule(
                [
                    ask("Name?", min_length=2, max_length=5),
                    say("{actor} is {result}", "actor"),
                ]
            )
        ],
    )
    first = await start(world, owner, item)
    second = await start(world, guest, item)
    short = await reply(world, owner, item, first, view(first).submit, "x")
    assert short.message == "Enter 2 to 5 characters."
    await reply(world, guest, item, second, view(second).submit, "Gus")
    await reply(world, owner, item, first, view(first).submit, "Ola")
    assert chat(world, owner) == ["Owner is Ola"]
    world.transport.clear()


async def test_cancelling_or_leaving_stops_the_rule_and_a_second_question_waits_its_turn(
    world: World,
):
    owner = world.join("Owner", x=20, y=20)
    item = place(
        world,
        owner,
        rules=[rule([choose("Pick", "a, b"), say("after {result}", "actor")])],
    )
    asked = await start(world, owner, item)
    # A second firing while the first question is open doesn't ask again.
    world.transport.clear()
    world.server.item_runtime.item_last_use_ms.clear()
    await world.server._handle_message(
        owner, json.dumps({"type": "item_use", "itemId": item.id})
    )
    for _ in range(10):
        await asyncio.sleep(0)
    assert not [
        p
        for p in world.transport.packets_of_type(owner, ItemInteractionResultPacket)
        if p.view is not None
    ]
    cancelled = await reply(world, owner, item, asked, view(asked).back)
    assert cancelled.close
    assert chat(world, owner) == []

    await start(world, owner, item)
    for _ in range(3):  # walking away closes the question
        await step(world, owner, 1, 0)
    await world.server.item_runtime.rules.settle()
    assert owner.item_session is None
    assert chat(world, owner) == []


async def test_check_does_not_ask(world: World):
    owner = world.join("Owner", x=20, y=20)
    item = place(world, owner, rules=[rule([ask("Name?"), say("{result}")])])
    trace = await world.server.item_runtime.rules.run_rule(
        item, item.params["rules"][0], owner, dry_run=True
    )
    assert trace[0] == "ask Name?: would run."
    assert owner.item_session is None


async def test_a_question_closes_when_its_rule_changes_or_its_person_leaves(
    world: World, monkeypatch
):
    from app.item_rules import prompts

    owner = world.join("Owner", x=20, y=20)
    guest = world.join("Guest", x=20, y=20)
    item = place(
        world, owner, rules=[rule([choose("Pick", "a, b"), say("after {result}")])]
    )
    # Editing the rule closes the open question; a late answer runs nothing.
    asked = await start(world, owner, item)
    other = await start(world, guest, item)
    item.params["rules"][0]["enabled"] = False
    await world.server.item_runtime.broadcast_item(item)
    assert owner.item_session is None and guest.item_session is None
    late = await reply(world, owner, item, asked, view(asked).rows[0].action)
    assert not late.ok
    assert chat(world, owner) == [] and chat(world, guest) == []
    del other

    # Disconnecting closes it too, and the other person's question stays open.
    item.params["rules"][0]["enabled"] = True
    await world.server.item_runtime.broadcast_item(item)
    await start(world, owner, item)
    kept = await start(world, guest, item)
    await world.server.item_runtime.prepare_client_disconnect(owner)
    assert guest.item_session is not None
    await reply(world, guest, item, kept, view(kept).rows[1].action)
    assert chat(world, guest) == ["after b"]

    # So does no answer in time.
    monkeypatch.setattr(prompts, "TIMEOUT_SECONDS", 0.01)
    await start(world, guest, item)
    await world.server.item_runtime.rules.settle()
    assert guest.item_session is None
    closed = [
        p for p in world.transport.packets_of_type(guest, ItemSessionClosedPacket)
    ]
    assert closed[-1].reason == "The question timed out."
    assert chat(world, guest) == []


async def test_restore_stops_a_waiting_question_and_wait_promptly(make_world, tmp_path):
    from .test_checkpoints import request

    world = make_world(state_file=tmp_path / "items.json")
    owner = world.join("Owner", x=20, y=20)
    item = place(world, owner, rules=[rule([choose("Pick", "a, b"), say("{result}")])])
    waiting = place(
        world,
        owner,
        rules=[rule([{"kind": "wait", "args": {"seconds": 30}}, say("late")])],
    )
    saved = await request(world, owner, "capture", label="Before")
    identifier = saved.checkpoints[0].id
    await start(world, owner, item)
    world.server.item_runtime.item_last_use_ms.clear()
    await world.server._handle_message(
        owner, json.dumps({"type": "item_use", "itemId": waiting.id})
    )
    for _ in range(10):
        await asyncio.sleep(0)
    preview = await request(world, owner, "preview", checkpointId=identifier)
    restored = await asyncio.wait_for(
        request(
            world,
            owner,
            "restore",
            checkpointId=identifier,
            worldRevision=preview.preview.worldRevision,
        ),
        timeout=5,
    )
    assert restored.ok
    await asyncio.wait_for(world.server.item_runtime.rules.settle(), timeout=5)
    assert owner.item_session is None
    assert not world.server.item_runtime.rules.prompts._open
    assert "late" not in chat(world, owner)


def test_number_limits_and_steps_stay_within_safe_bounds():
    from app.item_rules.prompts import number_answer, number_limits

    assert number_limits(-2e9, None, None) == (
        "Minimum must be from -1,000,000,000 to 1,000,000,000."
    )
    assert number_limits(None, None, 1e-9) == "Step must be at least 0.000001."
    assert number_limits(5, 1, None) == "Minimum is above Maximum, so no answer fits."
    assert number_limits(None, 0.5, 2) is None  # 0 fits
    assert number_limits(0.1, 0.5, None) is None
    assert number_limits(None, None, None) is None
    unbounded = number_answer(None, None, None)
    assert unbounded("-999999999.5") == "-999999999.5"
    for typed in ("1e10", "inf", "nan"):
        try:
            unbounded(typed)
        except ValueError:
            continue
        raise AssertionError(typed)
    tenths = number_answer(-1, None, 0.1)
    assert tenths("0.3") == "0.3" and tenths("-1") == "-1"
    try:
        tenths("0.35")
    except ValueError as exc:
        assert str(exc) == "Enter a number in steps of 0.1 from -1."
    else:
        raise AssertionError("0.35 was accepted")
    tiny = number_answer(None, None, 0.000001)
    assert tiny("123456.000001") == "123456.000001"


async def test_ask_limits_are_optional_numbers_that_take_variables(world: World):
    from app.item_rules.model import validate_rules

    from .test_item_rules_editor import Editor

    stored = validate_rules([rule([ask("Name?")])])[0]["actions"][0]["args"]
    assert stored["max_length"] == 500
    assert (stored["minimum"], stored["maximum"], stored["step"]) == ("", "", "")

    owner = world.join("Owner", x=20, y=20)
    item = place(world, owner)
    editor = Editor(world, owner, item)
    await editor.open()
    await editor.choose("Add rule")
    await editor.choose("Add action")
    kinds = await editor.choose("Kind")
    await editor.send(next(r for r in kinds.view.rows if r.label == "Ask").action)
    assert (await editor.adjust("Answer", "next")).message == "number"
    assert editor.row("Minimum").label == "Minimum"
    assert (await editor.adjust("Minimum", "next")).message == "1"
    assert (await editor.type_into("Minimum", "-2.5")).message == "-2.5"
    assert (await editor.type_into("Maximum", "{var:top}")).ok
    assert (await editor.type_into("Step", "")).ok
    refused = await editor.type_into("Step", "tiny")
    assert not refused.ok
    await editor.send(editor.view.back)
    await editor.send(editor.view.back)
    await editor.choose("Save rule")
    saved = item.params["rules"][0]["actions"][0]["args"]
    assert (saved["minimum"], saved["maximum"], saved["step"]) == (
        -2.5,
        "{var:top}",
        "",
    )
