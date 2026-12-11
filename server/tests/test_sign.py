"""Signs: a widget preset that reads its text privately to whoever uses it."""

from __future__ import annotations

import json

from app.models import ItemActionResultPacket

from .conftest import World
from .test_item_rules import chat, use


async def add_sign(world: World, client):
    await world.server._handle_message(
        client,
        json.dumps({"type": "item_add", "itemType": "widget", "preset": "sign"}),
    )
    result = world.transport.last_packet_of_type(client, ItemActionResultPacket)
    assert result.ok and result.itemId is not None
    return world.server.items[result.itemId]


async def edit_text(world: World, client, sign, value) -> bool:
    await world.server._handle_message(
        client,
        json.dumps(
            {
                "type": "item_update",
                "itemId": sign.id,
                "fieldEdit": {
                    "field": "var:text",
                    "operation": "set",
                    "value": value,
                    "expectedVersion": sign.version,
                },
            }
        ),
    )
    return world.transport.last_packet_of_type(client, ItemActionResultPacket).ok


async def test_a_sign_reads_its_whole_text_only_to_the_reader(world: World):
    owner = world.join("Owner", x=20, y=20)
    reader = world.join("Reader", x=20, y=20, permissions={"item.use"})
    sign = await add_sign(world, owner)
    assert sign.title == "Sign"
    world.transport.clear()
    await use(world, reader, sign)
    assert chat(world, reader) == ["This sign is blank."]

    text = "x" * 1000
    assert await edit_text(world, owner, sign, text)
    world.transport.clear()
    await use(world, reader, sign)
    assert chat(world, reader) == [text]
    assert chat(world, owner) == []


async def test_only_its_editors_change_a_signs_text(world: World):
    owner = world.join("Owner", x=20, y=20)
    visitor = world.join("Visitor", permissions={"item.edit.own", "item.use"})
    sign = await add_sign(world, owner)
    assert not await edit_text(world, visitor, sign, "changed")
    assert await edit_text(world, owner, sign, "Welcome")
    assert sign.params["ruleVariables"][0]["initial"] == "Welcome"
