"""Use text templates and who hears an item's use messages."""

from __future__ import annotations

import json

import pytest

from app.item_type_handlers import get_item_type_handler
from app.models import BroadcastChatMessagePacket, ItemActionResultPacket
from app.protocol_models.spaces import NamedRegion

from .conftest import World


def chat(world: World, client) -> list[str]:
    return [
        packet.message
        for packet in world.transport.packets_of_type(
            client, BroadcastChatMessagePacket
        )
    ]


async def use(world: World, actor, item) -> ItemActionResultPacket:
    await world.server._handle_message(
        actor, json.dumps({"type": "item_use", "itemId": item.id})
    )
    return world.transport.last_packet_of_type(actor, ItemActionResultPacket)


def place(world: World, actor, item_type: str, **params):
    item = world.server.item_service.default_item(actor, item_type)
    item.params.update(params)
    world.server.item_service.add_item(item)
    return item


async def test_default_switch_text_reaches_only_nearby_players(world: World):
    actor = world.join("Switcher", x=20, y=20)
    nearby = world.join("Near", x=22, y=20)
    distant = world.join("Far", x=0, y=0)
    radio = place(world, actor, "radio_station", useTextScope="nearby")
    world.transport.clear()

    result = await use(world, actor, radio)

    assert result.message == "You turn off radio."
    assert chat(world, nearby) == ["Switcher turns off radio."]
    assert chat(world, distant) == []


async def test_custom_text_renders_known_placeholders_only(world: World):
    actor = world.join("Switcher", x=20, y=20)
    nearby = world.join("Near", x=21, y=20)
    radio = place(
        world,
        actor,
        "radio_station",
        useTextScope="nearby",
        useTextSelf="{actor} flips {item}: {result} {missing} {item.__class__}",
        useTextOthers="{actor} flipped {item}",
    )
    world.transport.clear()

    result = await use(world, actor, radio)

    assert result.message == "Switcher flips radio: off {missing} {item.__class__}"
    assert chat(world, nearby) == ["Switcher flipped radio"]


async def test_everyone_and_region_scopes(world: World):
    actor = world.join("Switcher", x=20, y=20)
    distant = world.join("Far", x=0, y=0)
    radio = place(world, actor, "radio_station", useTextScope="everyone")
    world.transport.clear()
    await use(world, actor, radio)
    assert chat(world, distant) == ["Switcher turns off radio."]

    hall = NamedRegion(
        id="hall", name="Hall", floorZ=0, startX=0, startY=0, endX=40, endY=20
    )
    world.server.region_service._store_region(hall)
    outside = world.join("Outside", x=20, y=30)
    radio.params["useTextScope"] = "region"
    world.server.item_runtime.item_last_use_ms.clear()
    world.transport.clear()
    await use(world, actor, radio)
    assert chat(world, distant) == ["Switcher turns on radio."]
    assert chat(world, outside) == []


async def test_empty_others_text_keeps_a_use_private(world: World):
    actor = world.join("Switcher", x=20, y=20)
    nearby = world.join("Near", x=21, y=20)
    radio = place(
        world, actor, "radio_station", useTextScope="nearby", useTextOthers=""
    )
    world.transport.clear()

    result = await use(world, actor, radio)

    assert result.message == "You turn off radio."
    assert chat(world, nearby) == []


def test_use_text_fields_are_validated(world: World):
    actor = world.join("Builder")
    item = world.server.item_service.default_item(actor, "widget")
    handler = get_item_type_handler("widget")
    with pytest.raises(ValueError):
        handler.validate_update(item, {**item.params, "useTextScope": "floor"})
    with pytest.raises(ValueError):
        handler.validate_update(item, {**item.params, "useTextSelf": "x" * 256})
    assert (
        handler.validate_update(item, {**item.params, "useTextOthers": ""})[
            "useTextOthers"
        ]
        == ""
    )


async def test_radio_use_text_reaches_everyone_by_default(world: World):
    actor = world.join("Listener", x=20, y=20)
    distant = world.join("Far", x=0, y=0)
    radio = place(world, actor, "radio_station")
    assert radio.params["useTextScope"] == "everyone"
    world.transport.clear()
    await use(world, actor, radio)
    assert chat(world, distant) != []
