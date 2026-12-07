"""Teleporter item plugin metadata, validation, and action tests."""

from __future__ import annotations

import json

import pytest

from app.item_service import ItemService
from app.items.types.teleporter.actions import use_item
from app.items.types.teleporter.definition import (
    CAPABILITIES,
    DEFAULT_DESTINATION,
    DEFAULT_TITLE,
)
from app.items.types.teleporter.validator import validate_update
from app.models import ItemActionResultPacket


def test_teleporter_defaults_and_destination_metadata(world) -> None:
    """A new teleporter exposes its metadata through the UI catalog."""

    service = ItemService()
    item = service.default_item(world.connect("tester"), "teleporter")
    definitions = world.server._build_ui_definitions()
    teleporter = next(
        entry for entry in definitions["itemTypes"] if entry["type"] == "teleporter"
    )
    destination_metadata = teleporter["propertyMetadata"]["destination"]

    assert item.title == DEFAULT_TITLE
    assert item.params["destination"] == DEFAULT_DESTINATION
    assert item.params["emitSound"] == "/sounds/whirr.ogg"
    assert item.params["emitRange"] == 5
    assert item.params["emitVolume"] == 100
    assert item.params["emitEffects"] == []
    assert teleporter["capabilities"] == list(CAPABILITIES)
    assert destination_metadata["valueType"] == "coordinates"
    assert destination_metadata["label"] == "Destination"
    assert destination_metadata["maxLength"] == 100


def test_teleporter_validator_normalizes_three_integer_coordinates(world) -> None:
    """Destination syntax is normalized independently of authored platforms."""

    service = ItemService()
    item = service.default_item(world.connect("tester"), "teleporter")

    validated = validate_update(
        item,
        {
            "destination": "  -12, 003, +40  ",
            "unexpected": "discarded",
        },
    )

    assert validated == {"destination": "-12, 3, 40"}


@pytest.mark.parametrize(
    "destination",
    [
        "",
        "1, 2",
        "1, 2, 3, 4",
        "1, 2.5, 3",
        "1; 2; 3",
        None,
        [1, 2, 3],
        "1" * 101,
    ],
)
def test_teleporter_validator_rejects_non_coordinate_text(world, destination) -> None:
    """Destination edits must contain exactly three integer values."""

    service = ItemService()
    item = service.default_item(world.connect("tester"), "teleporter")

    expected_message = (
        "100 characters or less"
        if isinstance(destination, str) and len(destination) > 100
        else "exactly three integers"
    )
    with pytest.raises(ValueError, match=expected_message):
        validate_update(item, {"destination": destination})


def test_teleporter_use_returns_server_teleport_intent(world) -> None:
    """Using a teleporter returns its destination for generic runtime handling."""

    service = ItemService()
    item = service.default_item(world.connect("tester"), "teleporter")
    item.params["destination"] = "4, 5, 40"

    result = use_item(item, "tester", lambda _params: "")

    assert result.teleport_destination == (4, 5, 40)
    assert result.self_message == "You teleport to 4, 5, 40."
    assert result.others_message == "tester teleports to 4, 5, 40."


async def test_authoring_preserves_unfinished_teleporter_destinations(world) -> None:
    """Creation, versioned edits, copying and hydration preserve draft landings."""

    server, transport = world.server, world.transport
    actor = world.join("builder", x=5, y=6)
    server.platform_service.platforms["ground"].teleportable = False

    async def send(**packet):
        await server._handle_message(actor, json.dumps(packet))
        return transport.last_packet_of_type(actor, ItemActionResultPacket)

    created = await send(type="item_add", itemType="teleporter")
    assert created.ok
    item = server.item_service.items[created.itemId]
    assert item.params["destination"] == DEFAULT_DESTINATION
    opened_version = item.version
    raw_destination = "+041, 6, 40"
    edit = await send(
        type="item_update",
        itemId=item.id,
        fieldEdit=dict(
            field="destination",
            operation="set",
            expectedVersion=opened_version,
            value=raw_destination,
        ),
    )
    assert edit.ok and edit.acceptedField == {
        "id": "destination",
        "value": "41, 6, 40",
        "displayValue": "41, 6, 40",
    }
    invalid = await send(
        type="item_update",
        itemId=item.id,
        fieldEdit=dict(
            field="destination",
            operation="set",
            expectedVersion=item.version,
            value="1000001, 6, 40",
        ),
    )
    assert not invalid.ok and "must be between" in invalid.message
    copied = await send(type="item_duplicate", itemId=item.id)
    assert copied.ok

    restored = ItemService(geometry=server.platform_service)
    restored.restore_state(server.item_service.dump_state())
    assert {
        item_id: item.params["destination"] for item_id, item in restored.items.items()
    } == {created.itemId: "41, 6, 40", copied.itemId: "41, 6, 40"}

    invalid_state = server.item_service.dump_state()
    invalid_state[0]["params"]["destination"] = "41, 6, -1000001"
    with pytest.raises(ValueError, match="must be between"):
        restored.restore_state(invalid_state)
