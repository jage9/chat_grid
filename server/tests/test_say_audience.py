"""The Say action reaches the players its Who and Where choose."""

from __future__ import annotations

from copy import deepcopy

import pytest

from app.item_editor import editor_fields
from app.protocol_models.items import ItemUpsertPacket
from app.protocol_models.spaces import NamedRegion

from .conftest import World
from .test_item_rules import chat, place, rule, use


@pytest.mark.parametrize(
    ("who", "where", "readers"),
    [
        ("actor", "grid", {"Actor"}),
        ("others", "nearby", {"Near"}),
        ("everyone", "nearby", {"Actor", "Near"}),
        ("others", "region", {"Near", "Hall"}),
        ("everyone", "grid", {"Actor", "Near", "Hall", "Away"}),
    ],
)
async def test_who_and_where_choose_the_readers_once_each(
    world: World, who, where, readers
):
    world.server.region_service._store_region(
        NamedRegion(
            id="hall",
            name="Hall",
            startZ=0,
            endZ=0,
            startX=0,
            startY=0,
            endX=40,
            endY=20,
        )
    )
    actor = world.join("Actor", x=20, y=20)
    players = [
        actor,
        world.join("Near", x=21, y=20),
        world.join("Hall", x=0, y=0),
        world.join("Away", x=20, y=60),
    ]
    say = {"kind": "say", "args": {"text": "Hello.", "who": who, "where": where}}
    item = place(world, actor, rules=[rule([say])])
    world.transport.clear()

    await use(world, actor, item)

    heard = {player.nickname: chat(world, player) for player in players}
    assert {name for name, lines in heard.items() if lines} == readers
    assert all(lines in ([], ["Hello."]) for lines in heard.values())


async def test_radio_switches_through_its_rule_and_tells_the_whole_grid(
    world: World,
):
    actor = world.join("Listener", x=20, y=20)
    away = world.join("Away", x=0, y=90)
    radio = world.server.item_service.default_item(actor, "radio_station")
    world.server.item_service.add_item(radio)
    ids = {row["id"] for row in editor_fields(radio)}
    assert not ids & {"useTextSelf", "useTextOthers", "useTextScope"}
    world.transport.clear()

    await use(world, actor, radio)

    assert radio.params["enabled"] is False
    assert (
        world.transport.last_packet_of_type(away, ItemUpsertPacket).item.params[
            "enabled"
        ]
        is False
    )
    assert chat(world, actor) == ["You turn off radio."]
    assert chat(world, away) == ["Listener turns off radio."]
    world.transport.clear()
    await use(world, actor, radio)
    assert radio.params["enabled"] is True
    assert chat(world, away) == ["Listener turns on radio."]


def test_widgets_have_no_use_text_fields(world: World):
    actor = world.join("Builder")
    widget = world.server.item_service.default_item(actor, "widget")
    ids = {row["id"] for row in editor_fields(widget)}
    assert not ids & {"useTextSelf", "useTextOthers", "useTextScope"}


def load(tmp_path, *records):
    import json

    from app.item_service import ItemService

    from .test_legacy_wheel_dice import record

    state_file = tmp_path / "items.json"
    state_file.write_text(
        json.dumps([record(*entry) for entry in records]), encoding="utf-8"
    )
    return ItemService(state_file=state_file).items


def audiences(item) -> list[tuple]:
    return [
        (part["args"]["text"], part["args"]["who"], part["args"]["where"])
        for entry in item.params["rules"]
        for part in entry["actions"]
        if part["kind"] == "say"
    ]


def test_saved_say_actions_keep_their_readers(tmp_path):
    def says(*targets):
        return [{"kind": "say", "args": {"text": to, "to": to}} for to in targets]

    items = load(
        tmp_path,
        (
            "bell",
            "widget",
            {
                "useTextScope": "region",
                "rules": [
                    {
                        "id": "r",
                        "when": {"kind": "used"},
                        "actions": says("actor", "others", "nearby", "everyone"),
                    }
                ],
            },
        ),
        (
            "plain",
            "widget",
            {"rules": [rule([{"kind": "say", "args": {"text": "x"}}])]},
        ),
    )
    assert audiences(items["bell"]) == [
        ("actor", "actor", "nearby"),
        # Others reached wherever the item's own use text did.
        ("others", "others", "region"),
        ("nearby", "everyone", "nearby"),
        ("everyone", "everyone", "grid"),
    ]
    # A Say without a recorded audience reaches everyone nearby, as before.
    assert audiences(items["plain"]) == [("x", "everyone", "nearby")]


def test_saved_radios_gain_their_switch_rule_once(tmp_path):
    old = {
        "enabled": True,
        "useTextSelf": "You tune {item} {result}.",
        "useTextOthers": "{actor} tunes {item} {result}.",
        "useTextScope": "nearby",
        "rules": [rule([{"kind": "say", "args": {"text": "Own.", "to": "actor"}}])],
    }
    items = load(
        tmp_path, ("old", "radio_station", old), ("new", "radio_station", {"rules": []})
    )
    radio = items["old"]
    assert [entry["id"] for entry in radio.params["rules"]] == ["switch", "r1"]
    # Radio use text reached the whole grid unless it was kept to a region.
    assert audiences(radio)[:2] == [
        ("You tune {item} {result}.", "actor", "nearby"),
        ("{actor} tunes {item} {result}.", "others", "grid"),
    ]
    assert "useTextSelf" not in radio.params
    # A radio saved after this change keeps the rules it was saved with.
    assert items["new"].params["rules"] == []


def test_saved_region_radio_keeps_announcing_to_its_region(tmp_path):
    old = {"enabled": True, "useTextSelf": "On.", "useTextScope": "region"}
    radio = load(tmp_path, ("old", "radio_station", old))["old"]
    assert audiences(radio)[1][1:] == ("others", "region")


def test_radios_converted_with_nearby_announcements_reach_the_grid(tmp_path):
    from app.items.types.radio_station.definition import SWITCH_RULE

    def converted(author):
        switch = deepcopy(SWITCH_RULE)
        switch["actions"][2]["args"]["where"] = "nearby"
        return {"enabled": True, "rules": [{**switch, "authorId": author}]}

    items = load(
        tmp_path,
        ("unedited", "radio_station", converted("preset")),
        ("chosen", "radio_station", converted("builder")),
    )
    assert audiences(items["unedited"])[1][1:] == ("others", "grid")
    # A builder who saved the rule with nearby chose it; it stays.
    assert audiences(items["chosen"])[1][1:] == ("others", "nearby")
