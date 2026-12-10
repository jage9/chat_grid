"""Contained items retain their identity across location and durable world changes."""

import pytest

from app.item_service import ItemService
from app.protocol_models.items import ItemProtection
from app.world_restore import public_world
from .test_persistent_inventory import checkpoint, enter, grid_at, hold, retire


def put_inside(service, item, parent):
    """Move an existing item into its parent without rebuilding its authored data."""
    contained = item.model_copy(update={"parentItemId": parent.id, "carrierId": None})
    service.add_item(contained)
    return contained


def test_contained_lookup_and_location_changes_preserve_subtrees(world):
    owner = world.join("Owner")
    service = world.server.item_service
    parent, child, nested = [service.default_item(owner, "widget") for _ in range(3)]
    child = child.model_copy(update={"stock": 5})
    nested = nested.model_copy(update={"stock": 0})
    for item in (parent, child, nested):
        service.add_item(item)
    child = put_inside(service, child, parent)
    nested = put_inside(service, nested, child)
    assert set(service.items) == {parent.id}
    assert service.children(parent.id) == [child]
    assert service.children(child.id) == [nested]
    assert service.root_item(nested.id) is parent
    assert service.find_item(nested.id) is nested
    assert {item.id for item in service.all_items()} == {parent.id, child.id, nested.id}
    assert [item.id for item in service.items_on_square(owner.x, owner.y, owner.z)] == [
        parent.id
    ]
    assert "parentItemId" not in nested.model_dump()
    assert "stock" not in nested.model_dump()
    restored = ItemService()
    restored.restore_state(list(reversed(service.dump_state())))
    assert restored.root_item(nested.id).id == parent.id
    assert restored.find_item(child.id).stock == 5
    assert restored.find_item(nested.id).stock == 0
    assert {item.id for item in restored.all_items()} == {
        parent.id,
        child.id,
        nested.id,
    }
    with pytest.raises(ValueError, match="contents"):
        service.remove_item(parent.id)
    with pytest.raises(ValueError, match="cycle"):
        service.add_item(parent.model_copy(update={"parentItemId": nested.id}))
    assert service.find_item(parent.id) is parent
    resting = service.resting_positions[parent.id]
    carried_parent = parent.model_copy(update={"carrierId": owner.id, "x": 20, "y": 20})
    service.add_item(carried_parent)
    assert service.find_item(child.id).stock == 5
    assert service.resting_positions[parent.id] == resting
    service.add_item(parent)
    child = child.model_copy(update={"parentItemId": None, "carrierId": owner.id})
    service.add_item(child)
    assert service.find_item(child.id).stock == 5
    child = put_inside(service, child, parent)
    assert service.find_item(child.id).stock == 5
    child = child.model_copy(update={"parentItemId": None, "carrierId": owner.id})
    service.add_item(child)
    assert service.children(parent.id) == []
    assert service.root_item(nested.id) is child
    assert service.find_carried_items(owner.id) == [child]
    service.remove_item(nested.id)
    assert service.find_item(nested.id) is None


@pytest.mark.parametrize("invalid", ["missing", "self", "cycle", "held", "carried"])
def test_invalid_saved_locations_do_not_replace_current_state(world, invalid):
    service = world.server.item_service
    owner = world.join("Owner")
    parent, child = [service.default_item(owner, "widget") for _ in range(2)]
    service.add_item(parent)
    service.add_item(child)
    records = service.dump_state()
    records[1]["parentItemId"] = parent.id
    if invalid == "missing":
        records[1]["parentItemId"] = "missing"
    elif invalid == "self":
        records[1]["parentItemId"] = child.id
    elif invalid == "cycle":
        records[0]["parentItemId"] = child.id
    elif invalid == "held":
        records[1]["holderId"] = owner.user_id
    else:
        records[1]["carrierId"] = owner.id
    with pytest.raises(ValueError):
        service.restore_state(records)
    assert set(service.items) == {parent.id, child.id}
    assert list(service.all_items()) == [parent, child]


@pytest.mark.parametrize("stock", [7, 0])
async def test_contained_items_survive_account_logout_restart_and_checkpoint_restore(
    make_world, tmp_path, monkeypatch, stock
):
    world = grid_at(make_world, tmp_path, monkeypatch)
    keeper = await enter(world, "keeper", register=True)
    service = world.server.item_service
    parent = hold(world, keeper, keeper)
    child = service.default_item(keeper, "widget").model_copy(update={"stock": stock})
    child.quantity = 7
    child.ruleState = {"vars": {"score": 9}}
    child.sourceId = "original-source"
    child.protection = ItemProtection(
        authorityId=keeper.user_id, authorityName="Keeper", duplicate=True
    )
    child.params["description"] = "Retained settings"
    child.x, child.y, child.z = 999, 999, 4000
    child = put_inside(service, child, parent)
    assert world.server.item_runtime._owned_item_count(keeper.user_id) == 2
    assert {row["id"] for row in public_world(world.server)["items"]} == {parent.id}
    await world.server._disconnect_client(keeper)
    assert service.root_item(child.id) is parent
    assert child.id not in service.items
    world.server._flush_state_save()
    world.server.item_service.save_state()
    await retire(world)
    world.server.auth_service.close()

    restarted = grid_at(make_world, tmp_path, monkeypatch)
    again = await enter(restarted, "keeper")
    service = restarted.server.item_service
    back = service.find_item(child.id)
    assert back.parentItemId == parent.id
    assert back.stock == stock
    assert (back.quantity, back.ruleState, back.sourceId) == (
        7,
        child.ruleState,
        child.sourceId,
    )
    assert back.params["description"] == "Retained settings"
    assert back.protection == child.protection
    assert service.root_item(child.id).carrierId == again.id
    admin = restarted.join("Admin")
    saved = await checkpoint(restarted, admin, action="capture", label="Contents")
    assert saved.ok, saved.message
    checkpoint_id = saved.checkpoints[0].id
    service.remove_item(child.id)
    preview = await checkpoint(
        restarted, admin, action="preview", checkpointId=checkpoint_id
    )
    restored = await checkpoint(
        restarted,
        admin,
        action="restore",
        checkpointId=checkpoint_id,
        worldRevision=preview.preview.worldRevision,
    )
    assert restored.ok
    assert service.find_item(child.id).quantity == 7
    assert service.find_item(child.id).stock == stock
    assert service.root_item(child.id).carrierId == again.id
    assert child.id not in {
        row["id"] for row in public_world(restarted.server)["items"]
    }
    await retire(restarted)


@pytest.mark.parametrize("stock", [-1, 1.5, "2", True])
def test_invalid_persisted_stock_does_not_replace_existing_items(world, stock):
    service = world.server.item_service
    item = service.default_item(world.join("Owner"), "widget")
    service.add_item(item)
    records = service.dump_state()
    records[0]["stock"] = stock
    with pytest.raises(ValueError):
        service.restore_state(records)
    assert service.find_item(item.id) is item
