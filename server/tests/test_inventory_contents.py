"""Contained-item transitions use the shared inventory commit boundary."""

import pytest

from app.inventory import InventoryPlan, STALE
from app.models import (
    EffectStage,
    ItemRemovePacket,
    ItemUpsertPacket,
    NamedRegion,
    WorldSoundPacket,
)
from app.items.types.piano.songs import PIANO_SONGS


def items(world):
    """Create an author, a parent and a source with persistent authored state."""
    client = world.join("Builder", x=3, y=3)
    service = world.server.item_service
    parent = service.default_item(client, "widget")
    child = service.default_item(client, "widget")
    child.title = "Reward"
    child.params["description"] = "Keep this setting"
    service.add_item(parent)
    service.add_item(child)
    return client, parent, child


async def test_containment_moves_one_identity_and_releases_it_to_inventory(world):
    client, parent, child = items(world)
    runtime = world.server.item_runtime
    observer = world.join("Listener", x=4, y=3)
    world.server.region_service.regions["hall"] = NamedRegion(
        id="hall",
        name="Hall",
        startX=3,
        endX=4,
        startY=3,
        endY=3,
        startZ=0,
        endZ=0,
        effects=[EffectStage(effect="low_pass")],
    )
    original = child.model_dump()
    assert await runtime.inventory.move(client, child, parent) is None
    assert child.id not in runtime.items
    assert runtime.item_service.children(parent.id) == [child]
    assert child.parentItemId == parent.id
    assert child.createdBy == original["createdBy"]
    assert child.params == original["params"]
    assert not world.transport.packets_of_type(client, WorldSoundPacket)
    assert await runtime.inventory.move(client, child, destination="inventory") is None
    assert runtime.items[child.id] is child
    assert child.parentItemId is None
    assert child.carrierId == client.id
    assert runtime.item_service.children(parent.id) == []
    sounds = world.transport.packets_of_type(client, WorldSoundPacket)
    assert [(cue.sound, cue.actorId, cue.localFeedback) for cue in sounds] == [
        ("/sounds/item_pickup.ogg", client.id, True)
    ]
    heard = world.transport.packets_of_type(observer, WorldSoundPacket)
    assert [cue.playbackId for cue in heard] == [sounds[0].playbackId]
    assert heard[0].acousticAdmission == "accepted"
    assert heard[0].acousticPlan is not None
    assert heard[0].acousticPlan.sourceEnvironmentId == "region:hall"
    assert heard[0].acousticPlan.listenerEnvironmentId == "region:hall"


async def test_move_rechecks_permissions_and_location_before_commit(world):
    client, parent, child = items(world)
    inventory = world.server.item_runtime.inventory
    plan = InventoryPlan()
    assert inventory.plan_move(plan, client, child, parent) is None
    child.x += 1
    assert await inventory.apply(plan) == STALE
    assert child.parentItemId is None
    child.x -= 1
    plan = InventoryPlan()
    assert inventory.plan_move(plan, client, child, parent) is None
    client.permissions.clear()
    assert await inventory.apply(plan)
    assert child.parentItemId is None


async def test_nonempty_parent_cannot_be_consumed_merged_or_removed(world):
    client, parent, child = items(world)
    inventory = world.server.item_runtime.inventory
    assert await inventory.move(client, child, parent) is None
    for operation in (
        lambda: inventory.plan_remove(InventoryPlan(), parent),
        lambda: inventory.plan_merge(InventoryPlan(), parent, child, 1),
        lambda: inventory.plan_split(
            InventoryPlan(), parent, 1, carrier=client, position=(3, 3, 0)
        ),
    ):
        with pytest.raises(ValueError, match="contents"):
            operation()
    parent.carrierId = client.id
    plan = InventoryPlan()
    assert "contents" in inventory.plan_take(
        plan, client, client.user_id, {"match": "any"}, 1
    )
    assert child.parentItemId == parent.id


async def test_release_checks_carrying_limit_footprint_and_current_container(world):
    client, parent, child = items(world)
    runtime = world.server.item_runtime
    assert await runtime.inventory.move(client, child, parent) is None
    world.server.max_carried_items = 0
    assert (
        "carry"
        in (
            await runtime.inventory.move(client, child, destination="inventory")
        ).lower()
    )
    assert child.parentItemId == parent.id
    client.x = -100
    assert await runtime.inventory.move(client, child, destination="ground")
    assert child.parentItemId == parent.id


async def test_nested_move_rejects_cycles_and_preserves_descendant_ids(world):
    client, parent, child = items(world)
    inventory = world.server.item_runtime.inventory
    assert await inventory.move(client, child, parent) is None
    assert await inventory.move(client, parent, child)
    assert parent.parentItemId is None
    assert child.parentItemId == parent.id
    assert await inventory.move(client, parent, destination="inventory") is None
    assert child.parentItemId == parent.id
    assert world.server.item_service.find_item(child.id) is child


async def test_piano_moves_preserve_recording_and_publish_only_its_live_presence(world):
    client, parent, _ = items(world)
    service = world.server.item_service
    piano = service.default_item(client, "piano")
    piano.params["songId"] = "kept-recording"
    songs = service.dataset(PIANO_SONGS).songs
    songs["kept-recording"] = {"notes": [{"midi": 60}]}
    service.add_item(piano)
    inventory = world.server.item_runtime.inventory
    assert await inventory.move(client, piano, parent) is None
    assert (
        world.transport.last_packet_of_type(client, ItemRemovePacket).itemId == piano.id
    )
    assert world.transport.packets_of_type(client, ItemUpsertPacket) == []
    assert piano.params["songId"] == "kept-recording"
    assert songs == {"kept-recording": {"notes": [{"midi": 60}]}}
    assert await inventory.move(client, piano, destination="ground") is None
    assert (
        world.transport.last_packet_of_type(client, ItemUpsertPacket).item.id
        == piano.id
    )
    assert piano.params["songId"] == "kept-recording"
    assert len(songs) == 1


async def test_new_contained_item_keeps_normal_preset_rules_and_rechecks_quota(world):
    client, parent, _ = items(world)
    runtime = world.server.item_runtime
    assert (
        await runtime.inventory.create_contained(client, parent, "widget", "teleporter")
        is None
    )
    [child] = runtime.item_service.children(parent.id)
    assert child.params["rules"]
    assert child.parentItemId == parent.id
    assert world.transport.packets_of_type(client, ItemUpsertPacket) == []
    world.server.max_items_per_user = 4
    plan = InventoryPlan()
    draft = runtime.prepare_authored_item(client, "widget")
    assert runtime.inventory.plan_create_contained(plan, client, parent, draft) is None
    other = runtime.item_service.default_item(client, "clock")
    runtime.item_service.add_item(other)
    assert "maximum" in (await runtime.inventory.apply(plan)).lower()
    assert runtime.item_service.find_item(draft.id) is None
    assert runtime.item_service.children(parent.id) == [child]


async def test_stacked_parent_refuses_both_creation_offer_and_direct_creation(world):
    client, parent, _ = items(world)
    inventory = world.server.item_runtime.inventory
    parent.quantity = 2
    error = inventory.create_error(client, parent)
    assert "single item" in error
    assert await inventory.create_contained(client, parent, "widget") == error
    assert world.server.item_service.children(parent.id) == []


async def test_copy_prepared_before_a_source_gains_contents_is_refused(world):
    client, parent, child = items(world)
    runtime = world.server.item_runtime
    # The account's rule authority is queried from the live authenticated client.
    plan = InventoryPlan()
    assert (
        runtime.inventory.plan_issue(
            plan, parent.id, client, client.user_id, "inventory", 1, parent
        )
        is None
    )
    assert await runtime.inventory.move(client, child, parent) is None
    assert await runtime.inventory.apply(plan) == STALE
    assert list(runtime.item_service.all_items()) == [parent, child]
