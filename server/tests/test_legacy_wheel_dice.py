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
    assert ball.params["switchOnUse"] is False
    assert ball.params["useTextSelf"] == "You shake {item}."
    assert ball.params["ruleVariables"][0] == {
        "name": "spaces",
        "valueType": "text",
        "initial": 'yes, "as I see it, yes"',
        "shown": True,
    }
    spin = ball.params["rules"][0]
    assert [part["kind"] for part in spin["actions"]] == [
        "wait",
        "pick_random",
        "say",
        "say",
    ]
    assert {part["args"]["text"] for part in spin["actions"][2:]} == {
        "The 8-ball says: {result}"
    }
    assert "spaces" not in ball.params and "resultText" not in ball.params

    dice = items["d20"]
    assert dice.type == "widget"
    assert [
        (entry["name"], entry["initial"]) for entry in dice.params["ruleVariables"]
    ] == [("number", 1), ("sides", 20)]
    roll = dice.params["rules"][0]
    assert [part["args"].get("text") for part in roll["actions"][1:]] == [
        "You toss {item}: {result}.",
        "{actor} tosses {item}: {result}.",
    ]
    assert dice.params["useTextSelf"] == "" and dice.params["useTextOthers"] == ""
