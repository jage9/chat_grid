"""Saved wheels and dice load as the widget presets that replaced them."""

from __future__ import annotations

import json
from pathlib import Path

from app.item_presets import ITEM_PRESETS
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
    assert chat(world, roller)[-1].endswith(")."), "the roll result is said"
    assert (await Editor(world, roller, dice).open()).ok


def load_widgets(tmp_path: Path, *records: dict) -> dict:
    state_file = tmp_path / "items.json"
    state_file.write_text(json.dumps(list(records)), encoding="utf-8")
    return ItemService(state_file=state_file).items


def spoken(item) -> list[tuple]:
    return [
        (part["kind"], part["args"].get("text"), part["args"].get("who"))
        for part in item.params["rules"][0]["actions"]
        if part["kind"] != "pick_random"
    ]


def test_wheels_converted_with_widget_use_text_announce_the_spin(tmp_path: Path):
    """The first conversion left the spin wording in use text widgets no longer read."""

    def first_conversion(**use_text):
        spin = {
            "id": "spin",
            "when": {"kind": "used"},
            "actions": [
                {"kind": "wait", "args": {"seconds": 3}},
                {"kind": "pick_random", "args": {"choices": "{var:spaces}"}},
                {"kind": "say", "args": {"text": "{result}", "to": "actor"}},
                {"kind": "say", "args": {"text": "{result}", "to": "others"}},
            ],
            "authorId": "preset",
        }
        return {"useCooldownMs": 4000, "rules": [spin], **use_text}

    items = load_widgets(
        tmp_path,
        record(
            "kept",
            "widget",
            first_conversion(useTextSelf="You whirl {item}.", useTextOthers=""),
        ),
        record("stripped", "widget", first_conversion()),
    )
    assert spoken(items["kept"]) == [
        ("say", "You whirl {item}.", "actor"),
        ("say", "{actor} spins {item}.", "others"),
        ("wait", None, None),
        ("say", "{result}", "actor"),
        ("say", "{result}", "others"),
    ]
    assert "useTextSelf" not in items["kept"].params
    assert spoken(items["stripped"])[:2] == [
        ("say", "You spin {item}.", "actor"),
        ("say", "{actor} spins {item}.", "others"),
    ]


def test_unedited_preset_rules_take_the_current_timings(tmp_path: Path):
    def saved(preset, author="preset", wait=3):
        params = json.loads(json.dumps(ITEM_PRESETS[preset]["params"]))
        params.pop("useCooldownMs", None)
        actions = params["rules"][0]["actions"]
        params["rules"][0]["actions"] = [
            {**part, "args": {"seconds": wait}} if part["kind"] == "wait" else part
            for part in actions
            if not (preset == "dice" and part["kind"] == "wait")
        ]
        params["rules"][0]["authorId"] = author
        if preset == "dice":
            # Dice were first saved rolling straight away, then saying the result.
            params["rules"][0]["actions"] = [
                {
                    "kind": "roll",
                    "args": {"count": "{var:number}", "sides": "{var:sides}"},
                },
                {
                    "kind": "say",
                    "args": {"text": "You rolled {item}: {result}.", "who": "actor"},
                },
            ]
        return params

    def waits(item):
        return [
            part["args"]["seconds"]
            for part in item.params["rules"][0]["actions"]
            if part["kind"] == "wait"
        ]

    items = load_widgets(
        tmp_path,
        record("coin", "widget", saved("coin")),
        record("ball", "widget", saved("magic_8_ball") | {"useCooldownMs": 3000}),
        record("dice", "widget", saved("dice") | {"useCooldownMs": 1000}),
        record("edited", "widget", saved("coin", author="builder")),
    )
    assert (waits(items["coin"]), items["coin"].params["useCooldownMs"]) == ([1], 2000)
    assert (waits(items["ball"]), items["ball"].params["useCooldownMs"]) == ([2], 3000)
    assert [part["kind"] for part in items["dice"].params["rules"][0]["actions"]][
        :2
    ] == [
        "roll",
        "wait",
    ]
    assert waits(items["dice"]) == [0.5]
    # A builder's saved rule and its item's cooldown stay as they were.
    assert waits(items["edited"]) == [3]
    assert items["edited"].params.get("useCooldownMs") != 2000
