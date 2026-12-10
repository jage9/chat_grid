"""Stack admission, capacity and all-or-nothing splits and merges."""

from __future__ import annotations


import pytest
from pydantic import ValidationError

from app.item_editor import editor_fields
from app.item_stacks import MAX_QUANTITY
from app.protocol_models.items import ItemDropPacket, WorldItem

from .conftest import World
from .test_item_stacks import USER, held, send, ticket


def snapshot(world: World):
    return sorted(
        (i.id, i.carrierId, i.quantity, i.x, i.y)
        for i in world.server.item_service.items.values()
    )


async def test_a_full_stack_takes_no_more_and_another_slot_is_used(world: World):
    world.server.max_carried_items = 2
    owner = world.join("Owner", permissions=USER, x=4, y=4)
    ticket(world, owner, MAX_QUANTITY - 1, carrierId=owner.id)
    loose = ticket(world, owner, 5)

    # The held stack can't take 5 more, so the pickup keeps its own slot.
    picked = await send(world, owner, {"type": "item_pickup", "itemId": loose.id})
    assert picked.ok and loose.carrierId == owner.id
    assert sorted(i.quantity for i in held(world, owner)) == [5, MAX_QUANTITY - 1]

    # With no slot left and no stack with room, a pickup is refused and nothing moves.
    more = ticket(world, owner, MAX_QUANTITY - 4)
    before = snapshot(world)
    refused = await send(world, owner, {"type": "item_pickup", "itemId": more.id})
    assert not refused.ok and "carry at most 2" in refused.message
    assert snapshot(world) == before


async def test_a_hand_into_a_full_stack_falls_back_or_changes_nothing(world: World):
    world.server.max_carried_items = 1
    owner = world.join("Owner", permissions=USER, x=4, y=4)
    friend = world.join("Friend", permissions=USER | {"item.pickup_drop.any"}, x=5, y=4)
    mine = ticket(world, owner, 10, carrierId=owner.id)
    theirs = ticket(world, owner, MAX_QUANTITY - 2, carrierId=friend.id)
    total = mine.quantity + theirs.quantity

    # Friend's only slot holds a stack with room for 2: handing 3 can't merge or split off.
    before = snapshot(world)
    refused = await send(
        world,
        owner,
        {
            "type": "item_hand",
            "itemId": mine.id,
            "targetUserId": friend.user_id,
            "quantity": 3,
        },
    )
    assert not refused.ok and snapshot(world) == before

    # 2 fit: they join the friend's stack, and the units are conserved.
    handed = await send(
        world,
        owner,
        {
            "type": "item_hand",
            "itemId": mine.id,
            "targetUserId": friend.user_id,
            "quantity": 2,
        },
    )
    assert handed.ok and (mine.quantity, theirs.quantity) == (8, MAX_QUANTITY)
    assert mine.quantity + theirs.quantity == total


async def test_a_split_past_the_owner_limit_changes_neither_side(make_world):
    world = make_world(max_items_per_user=1)
    owner = world.join("Owner", permissions=USER, x=4, y=4)
    stack = ticket(world, owner, 5, carrierId=owner.id)
    before = snapshot(world)
    refused = await send(
        world, owner, {"type": "item_drop", "itemId": stack.id, "quantity": 2}
    )
    assert not refused.ok and "limit of 1" in refused.message
    assert snapshot(world) == before


async def test_items_with_their_own_resources_never_stack(world: World):
    owner = world.join("Owner", permissions=USER, x=4, y=4)
    piano = world.server.item_service.default_item(owner, "piano")
    world.server.item_service.add_item(piano)
    assert "stackable" not in {row["id"] for row in editor_fields(piano)}
    refused = await send(
        world,
        owner,
        {
            "type": "item_update",
            "itemId": piano.id,
            "field": "stackable",
            "value": True,
        },
    )
    assert not refused.ok and not piano.stackable


def test_quantities_stay_exact_at_the_boundaries():
    with pytest.raises(ValidationError):
        ItemDropPacket.model_validate(
            {"type": "item_drop", "itemId": "x", "quantity": MAX_QUANTITY + 1}
        )
    with pytest.raises(ValidationError):
        WorldItem.model_validate(
            {
                "id": "x",
                "type": "widget",
                "title": "t",
                "x": 0,
                "y": 0,
                "quantity": MAX_QUANTITY + 1,
            }
        )
