"""Signs: a widget preset that reads its text privately to whoever uses it."""

from __future__ import annotations

import json
from pathlib import Path

from app.item_service import ItemService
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


def test_saved_signs_load_as_the_sign_preset(tmp_path: Path):
    own = {"id": "own", "when": {"kind": "used"}, "conditions": [], "actions": []}
    state_file = tmp_path / "items.json"
    state_file.write_text(
        json.dumps(
            [
                {
                    "id": "s1",
                    "type": "sign",
                    "title": "Notice",
                    "x": 1,
                    "y": 1,
                    "z": 0,
                    "createdBy": "owner",
                    "createdAt": 1,
                    "updatedAt": 1,
                    "version": 4,
                    "params": {
                        "text": 'Open, "daily"',
                        "description": "A wooden board.",
                        "rules": [own],
                    },
                }
            ]
        ),
        encoding="utf-8",
    )
    sign = ItemService(state_file=state_file).items["s1"]
    assert (sign.type, sign.title, sign.version) == ("widget", "Notice", 4)
    assert sign.params["description"] == "A wooden board."
    assert sign.params["ruleVariables"][0]["name"] == "text"
    assert sign.params["ruleVariables"][0]["initial"] == 'Open, "daily"'
    assert [entry["id"] for entry in sign.params["rules"]][-1] == "own"
    assert "text" not in sign.params
