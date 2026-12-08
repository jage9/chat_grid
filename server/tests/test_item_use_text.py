"""Use text templates and who hears an item's use messages."""

from __future__ import annotations

import asyncio
import json
import re
from typing import cast

import pytest

from app.item_type_handlers import get_item_type_handler
from app.items.types.wheel.runtime import WheelRuntime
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


def instant_wheel(world: World) -> WheelRuntime:
    runtime = cast(WheelRuntime, world.server.item_runtime.runtimes["wheel"])

    async def no_wait(_seconds: float) -> None:
        return None

    runtime.sleep = no_wait
    return runtime


def place(world: World, actor, item_type: str, **params):
    item = world.server.item_service.default_item(actor, item_type)
    item.params.update(params)
    world.server.item_service.add_item(item)
    return item


async def test_default_dice_text_reaches_only_nearby_players(world: World):
    actor = world.join("Roller", x=20, y=20)
    nearby = world.join("Near", x=22, y=20)
    distant = world.join("Far", x=0, y=0)
    dice = place(world, actor, "dice")
    world.transport.clear()

    result = await use(world, actor, dice)

    assert re.fullmatch(r"You rolled Dice: \d+, \d+ \(total \d+\)\.", result.message)
    assert len(chat(world, nearby)) == 1
    assert re.fullmatch(
        r"Roller rolled Dice: \d+, \d+ \(total \d+\)\.", chat(world, nearby)[0]
    )
    assert chat(world, distant) == []


async def test_custom_text_renders_known_placeholders_only(world: World):
    actor = world.join("Roller", x=20, y=20)
    nearby = world.join("Near", x=21, y=20)
    dice = place(
        world,
        actor,
        "dice",
        number=1,
        sides=1,
        useTextSelf="{actor} shakes {item}: {result} {missing} {item.__class__}",
        useTextOthers="{actor} shook {item}",
    )
    world.transport.clear()

    result = await use(world, actor, dice)

    assert result.message == "Roller shakes Dice: 1 {missing} {item.__class__}"
    assert chat(world, nearby) == ["Roller shook Dice"]


async def test_everyone_and_region_scopes(world: World):
    actor = world.join("Switcher", x=20, y=20)
    distant = world.join("Far", x=0, y=0)
    widget = place(world, actor, "widget", useTextScope="everyone")
    world.transport.clear()
    await use(world, actor, widget)
    assert chat(world, distant) == ["Switcher turns off widget."]

    hall = NamedRegion(
        id="hall", name="Hall", floorZ=0, startX=0, startY=0, endX=40, endY=20
    )
    world.server.region_service._store_region(hall)
    outside = world.join("Outside", x=20, y=30)
    widget.params["useTextScope"] = "region"
    world.server.item_runtime.item_last_use_ms.clear()
    world.transport.clear()
    await use(world, actor, widget)
    assert chat(world, distant) == ["Switcher turns on widget."]
    assert chat(world, outside) == []


async def test_empty_others_text_keeps_wheel_private(world: World):
    actor = world.join("Spinner", x=20, y=20)
    nearby = world.join("Near", x=21, y=20)
    wheel = place(world, actor, "wheel", spaces="only", useTextOthers="")
    runtime = instant_wheel(world)
    world.transport.clear()

    result = await use(world, actor, wheel)
    await asyncio.gather(*tuple(runtime.tasks))

    assert result.message == "You spin wheel."
    assert chat(world, actor) == ["only"]
    assert chat(world, nearby) == []


async def test_wheel_result_text_reaches_nearby_only(world: World):
    actor = world.join("Spinner", x=20, y=20)
    nearby = world.join("Near", x=21, y=20)
    distant = world.join("Far", x=0, y=0)
    wheel = place(world, actor, "wheel", spaces="only", resultText="Landed: {result}")
    runtime = instant_wheel(world)
    world.transport.clear()

    await use(world, actor, wheel)
    await asyncio.gather(*tuple(runtime.tasks))

    assert chat(world, actor) == ["Landed: only"]
    assert chat(world, nearby) == ["Spinner spins wheel.", "Landed: only"]
    assert chat(world, distant) == []


def test_use_text_fields_are_validated(world: World):
    actor = world.join("Builder")
    item = world.server.item_service.default_item(actor, "wheel")
    handler = get_item_type_handler("wheel")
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
