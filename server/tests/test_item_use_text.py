"""Use text templates and who hears a teleporter's use messages."""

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


def teleporter(world: World, actor, **params):
    return place(world, actor, "teleporter", destination="25, 20, 0", **params)


async def test_default_text_reaches_only_nearby_players(world: World):
    actor = world.join("Traveller", x=20, y=20)
    nearby = world.join("Near", x=22, y=20)
    distant = world.join("Far", x=0, y=0)
    pad = teleporter(world, actor)
    world.transport.clear()

    result = await use(world, actor, pad)

    assert result.message == "You teleport to 25, 20, 0."
    assert chat(world, nearby) == ["Traveller teleports to 25, 20, 0."]
    assert chat(world, distant) == []


async def test_custom_text_renders_known_placeholders_only(world: World):
    actor = world.join("Traveller", x=20, y=20)
    nearby = world.join("Near", x=21, y=20)
    pad = teleporter(
        world,
        actor,
        useTextSelf="{actor} uses {item}: {result} {missing} {item.__class__}",
        useTextOthers="{actor} vanished",
    )
    world.transport.clear()

    result = await use(world, actor, pad)

    assert result.message == (
        "Traveller uses Teleporter: 25, 20, 0 {missing} {item.__class__}"
    )
    assert chat(world, nearby) == ["Traveller vanished"]


async def test_everyone_and_region_scopes(world: World):
    actor = world.join("Traveller", x=20, y=20)
    distant = world.join("Far", x=0, y=0)
    pad = teleporter(world, actor, useTextScope="everyone")
    world.transport.clear()
    await use(world, actor, pad)
    assert chat(world, distant) == ["Traveller teleports to 25, 20, 0."]

    hall = NamedRegion(
        id="hall", name="Hall", floorZ=0, startX=0, startY=0, endX=40, endY=20
    )
    world.server.region_service._store_region(hall)
    outside = world.join("Outside", x=20, y=30)
    other = world.join("Other", x=20, y=20)
    pad.params["useTextScope"] = "region"
    world.server.item_runtime.item_last_use_ms.clear()
    world.transport.clear()
    await use(world, other, pad)
    assert chat(world, distant) == ["Other teleports to 25, 20, 0."]
    assert chat(world, outside) == []


async def test_empty_others_text_keeps_a_use_private(world: World):
    actor = world.join("Traveller", x=20, y=20)
    nearby = world.join("Near", x=21, y=20)
    pad = teleporter(world, actor, useTextOthers="")
    world.transport.clear()

    result = await use(world, actor, pad)

    assert result.message == "You teleport to 25, 20, 0."
    assert chat(world, nearby) == []


def test_use_text_fields_are_validated(world: World):
    actor = world.join("Builder")
    item = world.server.item_service.default_item(actor, "teleporter")
    handler = get_item_type_handler("teleporter")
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


async def test_old_use_text_saved_on_a_widget_is_not_read(world: World):
    from . import test_item_rules as rules

    actor = world.join("Builder", x=20, y=20)
    nearby = world.join("Near", x=21, y=20)
    widget = rules.place(
        world,
        actor,
        useTextSelf="Old self text.",
        useTextOthers="Old others text.",
        rules=[rules.rule([rules.say("Rule.", "actor")])],
    )
    world.transport.clear()

    result = await rules.use(world, actor, widget)

    assert result.ok and result.message == ""
    assert chat(world, actor) == ["Rule."]
    assert chat(world, nearby) == []
