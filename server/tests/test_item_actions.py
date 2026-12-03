"""Action projections share the server's ownership, placement and elevator rules."""

import json
from pathlib import Path

import pytest

from app.models import (
    ItemActionsResultPacket,
    ItemActionResultPacket,
    WallDoor,
    DoorActionResultPacket,
)
from app.command_palette import project
from app.models import CommandMenuRequestPacket
from tests.conftest import World


async def test_management_subset_uses_grid_order_help_and_current_permissions(
    world, monkeypatch
):
    from app import ui_metadata

    expected = json.loads(
        (
            Path(__file__).parents[2]
            / "client/src/items/managementActions.fixture.json"
        ).read_text()
    )
    definitions = {
        row["id"]: row for row in ui_metadata.ITEM_MANAGEMENT_ACTION_DEFINITIONS
    }
    monkeypatch.setattr(
        ui_metadata,
        "ITEM_MANAGEMENT_ACTION_DEFINITIONS",
        [{**definitions[row["id"]], **row} for row in expected],
    )
    owner = world.join("owner")
    item = world.server.item_service.default_item(owner, "widget")
    item.x = item.y = 1
    world.server.item_service.add_item(item)
    await actions(world, owner, item.id)
    response = world.transport.last_packet_of_type(owner, ItemActionsResultPacket)
    assert [row.model_dump() for row in response.management[item.id]] == expected
    assert "edit" in {row.id for row in response.items[item.id]}
    assert not {"edit", "inspect", "pickup"}.intersection(
        row.id for row in response.management[item.id]
    )
    owner.permissions.clear()
    await actions(world, owner, item.id)
    assert (
        world.transport.last_packet_of_type(owner, ItemActionsResultPacket).management[
            item.id
        ]
        == []
    )


async def actions(world: World, client, item_id=None, *, nearby=False):
    await world.server._handle_message(
        client,
        json.dumps(
            {
                "type": "item_actions",
                "requestId": "actions",
                "itemId": item_id,
                "nearby": nearby,
            }
        ),
    )
    return world.transport.last_packet_of_type(client, ItemActionsResultPacket).items


async def selection(world: World, client, purpose):
    await world.server._handle_message(
        client,
        json.dumps(
            {
                "type": "item_actions",
                "requestId": purpose,
                "purpose": purpose,
            }
        ),
    )
    return world.transport.last_packet_of_type(client, ItemActionsResultPacket)


async def test_offered_remote_edit_and_manage_resolve_the_same_owned_target(world):
    owner = world.join("owner")
    item = world.server.item_service.default_item(owner, "widget")
    item.x = item.y = 1
    world.server.item_service.add_item(item)
    menu = project(
        world.server,
        owner,
        CommandMenuRequestPacket(
            type="command_menu",
            requestId="commands",
            supportedIds=["editItem", "openItemManagement", "pickupDropItem"],
        ),
    )
    assert {row["id"] for row in menu.actions} == {"editItem", "openItemManagement"}
    for purpose in ("edit", "manage"):
        response = await selection(world, owner, purpose)
        assert response.itemOrder == [item.id]
        assert response.selection["targets"][0]["itemId"] == item.id
    await world.server._handle_message(
        owner,
        json.dumps(
            {
                "type": "item_update",
                "itemId": item.id,
                "title": "Edited from another square",
            }
        ),
    )
    assert world.transport.last_packet_of_type(owner, ItemActionResultPacket).ok
    assert world.server.items[item.id].title == "Edited from another square"
    assert (await selection(world, owner, "pickup")).selection["targets"] == []
    owner.permissions.clear()
    assert (await selection(world, owner, "edit")).selection["targets"] == []
    await world.server._handle_message(
        owner,
        json.dumps({"type": "item_update", "itemId": item.id, "title": "Stale edit"}),
    )
    assert not world.transport.last_packet_of_type(owner, ItemActionResultPacket).ok
    assert world.server.items[item.id].title == "Edited from another square"
    assert len(world.server.items) == 1


async def test_use_and_secondary_use_share_mixed_grid_order_and_recheck_stale_targets(
    make_world,
):
    world = make_world(structure_presets={"brick": {"title": "Wall"}})
    actor = world.join("owner", x=4, y=4)
    board = world.server.item_service.default_item(actor, "whiteboard")
    world.server.item_service.add_item(board)
    wall = world.server.structure_service.add_wall(
        actor, preset_id="brick", direction="north"
    )
    wall.doors.append(
        WallDoor(
            id="studio", offset=0, title="Studio", unlockMode="keypad", hasPin=True
        )
    )
    for purpose in ("use", "secondaryUse"):
        response = await selection(world, actor, purpose)
        assert [target["kind"] for target in response.selection["targets"]] == [
            "door",
            "item",
        ]
        assert response.selection["targets"][0]["door"]["doorId"] == "studio"
        assert response.selection["targets"][1]["itemId"] == board.id
        assert response.selection["defaultTargetId"] is None
    actor.x += 2
    assert (await selection(world, actor, "use")).selection["targets"] == []
    await world.server._handle_message(
        actor, json.dumps({"type": "item_use", "itemId": board.id})
    )
    assert not world.transport.last_packet_of_type(actor, ItemActionResultPacket).ok


async def test_cabin_defaults_to_the_elevator_and_suppresses_floor_targets(world):
    actor = world.join("owner")
    car = world.server.item_service.default_item(actor, "elevator")
    world.server.item_service.add_item(car)
    board = world.server.item_service.default_item(actor, "whiteboard")
    world.server.item_service.add_item(board)
    actor.elevator_id = car.id
    for purpose in ("use", "secondaryUse"):
        response = await selection(world, actor, purpose)
        assert response.itemOrder == [car.id]
        assert response.selection["defaultTargetId"] == f"item/{car.id}"


async def test_door_use_follows_its_runtime_without_item_use_permission(make_world):
    world = make_world(structure_presets={"brick": {"title": "Wall"}})
    actor = world.join("guest", x=4, y=4, role="user", permissions=set())
    wall = world.server.structure_service.add_wall(
        actor, preset_id="brick", direction="north"
    )
    wall.doors.append(WallDoor(id="studio", offset=0, title="Studio"))
    target = (await selection(world, actor, "use")).selection["targets"][0]
    menu = project(
        world.server,
        actor,
        CommandMenuRequestPacket(
            type="command_menu",
            requestId="commands",
            supportedIds=["useItem"],
        ),
    )
    assert [row["id"] for row in menu.actions] == ["useItem"]
    assert target["kind"] == "door"
    await world.server._handle_message(
        actor,
        json.dumps(
            {
                "type": "door_action",
                "action": "open",
                "structureId": wall.id,
                "doorId": "studio",
                "revision": target["door"]["revision"],
            }
        ),
    )
    assert world.transport.last_packet_of_type(actor, DoorActionResultPacket).ok
    actor.x += 2
    assert (await selection(world, actor, "use")).selection["targets"] == []


@pytest.mark.asyncio
async def test_remote_owner_actions_and_pickup_proximity(world: World):
    owner = world.join(
        "owner",
        x=2,
        y=2,
        permissions={
            "item.edit.own",
            "item.pickup_drop.own",
            "item.transfer.own",
            "item.delete.own",
            "item.create",
        },
    )
    item = world.server.item_service.default_item(owner, "widget")
    world.server.item_service.add_item(item)
    owner.x += 1
    projection = await actions(world, owner, item.id)
    assert {action.id for action in projection[item.id]} == {
        "edit",
        "duplicate",
        "transfer",
    }
    assert await actions(world, owner, nearby=True) == {}
    owner.x = item.x
    projection = await actions(world, owner, item.id)
    assert {"edit", "duplicate", "transfer", "pickup", "delete"} <= {
        action.id for action in projection[item.id]
    }
    owner.permissions = set()
    assert (await actions(world, owner, item.id))[item.id] == []


@pytest.mark.asyncio
async def test_moving_and_other_occupied_elevators_hide_delete_and_recheck(
    world: World,
):
    owner = world.join("owner")
    rider = world.join("rider")
    item = world.server.item_service.default_item(owner, "elevator")
    world.server.item_service.add_item(item)
    assert "delete" in {
        action.id for action in (await actions(world, owner, item.id))[item.id]
    }
    rider.elevator_id = item.id
    assert "delete" not in {
        action.id for action in (await actions(world, owner, item.id))[item.id]
    }
    await world.server._handle_message(
        owner, json.dumps({"type": "item_delete", "itemId": item.id})
    )
    assert item.id in world.server.item_service.items
    assert (
        world.transport.last_packet_of_type(owner, ItemActionResultPacket).ok is False
    )
    rider.elevator_id = None
    item.params["state"] = "moving"
    assert "delete" not in {
        action.id for action in (await actions(world, owner, item.id))[item.id]
    }


@pytest.mark.asyncio
async def test_carrier_change_removes_actions_and_rejects_stale_execution(world: World):
    owner = world.join("owner")
    other = world.join("other")
    item = world.server.item_service.default_item(owner, "widget")
    world.server.item_service.add_item(item)
    assert (await actions(world, owner, item.id))[item.id]
    item.carrierId = other.id
    assert (await actions(world, owner, item.id))[item.id] == []
    await world.server._handle_message(
        owner, json.dumps({"type": "item_duplicate", "itemId": item.id})
    )
    assert len(world.server.item_service.items) == 1
    assert (
        world.transport.last_packet_of_type(owner, ItemActionResultPacket).ok is False
    )
    assert await actions(world, owner, "missing") == {}
