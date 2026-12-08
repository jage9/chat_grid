"""Saved wheels and dice load as the widget presets that replaced them."""

from __future__ import annotations

import json
from pathlib import Path

from app.item_service import ItemService


def record(item_id: str, item_type: str, params: dict) -> dict:
    return {
        "id": item_id,
        "type": item_type,
        "title": item_id,
        "x": 1,
        "y": 1,
        "z": 0,
        "createdBy": "owner",
        "createdAt": 1,
        "updatedAt": 1,
        "version": 7,
        "params": params,
    }


def test_saved_wheels_and_dice_become_rule_presets(tmp_path: Path) -> None:
    state_file = tmp_path / "items.json"
    state_file.write_text(
        json.dumps(
            [
                record(
                    "ball",
                    "wheel",
                    {
                        "spaces": 'yes, "as I see it, yes"',
                        "useTextSelf": "You shake {item}.",
                        "useTextOthers": "{actor} shakes {item}.",
                        "resultText": "The 8-ball says: {result}",
                        "useSound": "sounds/spin.ogg",
                    },
                ),
                record(
                    "d20",
                    "dice",
                    {
                        "number": 1,
                        "sides": 20,
                        "useTextSelf": "You toss {item}: {result}.",
                        "useTextOthers": "{actor} tosses {item}: {result}.",
                    },
                ),
            ]
        ),
        encoding="utf-8",
    )
    items = ItemService(state_file=state_file).items

    ball = items["ball"]
    assert ball.type == "widget" and ball.version == 7
    assert [entry["id"] for entry in ball.params["rules"]] == ["spin"]
    assert "useTextSelf" not in ball.params
    assert ball.params["ruleVariables"][0] == {
        "name": "spaces",
        "valueType": "text",
        "initial": 'yes, "as I see it, yes"',
        "shown": True,
    }
    spin = ball.params["rules"][0]
    # The old use text announces the spin before the wait, then the result follows.
    assert [
        (part["kind"], part["args"].get("text"), part["args"].get("who"))
        for part in spin["actions"]
    ] == [
        ("say", "You shake {item}.", "actor"),
        ("say", "{actor} shakes {item}.", "others"),
        ("wait", None, None),
        ("pick_random", None, None),
        ("say", "The 8-ball says: {result}", "actor"),
        ("say", "The 8-ball says: {result}", "others"),
    ]
    assert "spaces" not in ball.params and "resultText" not in ball.params

    dice = items["d20"]
    assert dice.type == "widget"
    assert [
        (entry["name"], entry["initial"]) for entry in dice.params["ruleVariables"]
    ] == [("number", 1), ("sides", 20)]
    roll = dice.params["rules"][0]
    assert [
        part["args"].get("text") for part in roll["actions"] if part["kind"] == "say"
    ] == [
        "You toss {item}: {result}.",
        "{actor} tosses {item}: {result}.",
    ]
    assert "useTextSelf" not in dice.params


async def test_a_converted_wheel_spins_and_opens_its_rules(make_world, tmp_path: Path):
    from .test_item_rules import chat, use
    from .test_item_rules_editor import Editor

    state_file = tmp_path / "items.json"
    old = record("wheel", "wheel", {"spaces": "red", "resultText": "Got {result}"})
    old.update(x=20, y=20, createdBy="owner")
    state_file.write_text(json.dumps([old]), encoding="utf-8")
    world = make_world(state_file=state_file)
    spinner = world.join("Spinner", x=20, y=20)

    async def no_wait(_seconds: float) -> None:
        return None

    world.server.item_runtime.rules.sleep = no_wait
    wheel = world.server.items["wheel"]
    await use(world, spinner, wheel)
    assert chat(world, spinner)[-1] == "Got red"
    opened = await Editor(world, spinner, wheel).open()
    assert opened.ok, opened.message


async def test_dice_saved_by_the_first_conversion_roll_again(
    make_world, tmp_path: Path
):
    from app.item_presets import ITEM_PRESETS

    from .test_item_rules import chat, use
    from .test_item_rules_editor import Editor

    # The first conversion saved the preset's rules as written, without the
    # fields an edit fills in.
    saved = record(
        "d6", "widget", json.loads(json.dumps(ITEM_PRESETS["dice"]["params"]))
    )
    saved.update(x=20, y=20)
    state_file = tmp_path / "items.json"
    state_file.write_text(json.dumps([saved]), encoding="utf-8")
    world = make_world(state_file=state_file)
    roller = world.join("Roller", x=20, y=20)
    dice = world.server.items["d6"]
    await use(world, roller, dice)
    assert chat(world, roller)[-1].startswith("You rolled d6: ")
    assert (await Editor(world, roller, dice).open()).ok
