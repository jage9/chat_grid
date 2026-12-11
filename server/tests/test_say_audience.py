"""The Say action reaches the players its Who and Where choose."""

from __future__ import annotations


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
