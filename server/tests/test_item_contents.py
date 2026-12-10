"""Exercise Contents authoring through the real item interaction packet handler."""

import json

from app.models import ItemInteractionResultPacket
from tests.conftest import World


def place(world: World, actor, kind="widget", title="Container", parent=None):
    """Insert one real item, optionally already inside another item."""
    item = world.server.item_service.default_item(actor, kind)
    item.title = title
    item.parentItemId = parent.id if parent else None
    world.server.item_service.add_item(item)
    return item


async def invoke(world: World, actor, root, action, value=None):
    """Submit an offered opaque action against the root's current session."""
    await world.server._handle_message(
        actor,
        json.dumps(
            {
                "type": "item_interaction",
                "itemId": root.id,
                "requestId": "contents-test",
                "action": action.model_dump()
                if hasattr(action, "model_dump")
                else action,
                "value": value,
                **({"sessionId": actor.item_session.id} if actor.item_session else {}),
            }
        ),
    )
    return world.transport.last_packet_of_type(actor, ItemInteractionResultPacket)


def row(result, identifier):
    """Find one offered row by stable identity, after checking its response."""
    assert result.ok, result.message
    return next(entry for entry in result.view.rows if entry.id == identifier)


async def test_author_moves_a_source_into_contents_edits_it_and_removes_it(world):
    actor = world.join("author")
    root = place(world, actor, "clock", "Machine")
    source = place(world, actor, title="Reward")
    source.ruleState = {"variables": {"kept": 7}}
    listing = await invoke(world, actor, root, {"id": "contents.list"})
    picker = await invoke(world, actor, root, row(listing, "move").action)
    assert root.id not in {entry.id for entry in picker.view.rows}
    moved = await invoke(world, actor, root, row(picker, source.id).action)
    assert moved.ok
    assert source.parentItemId == root.id
    assert source.id not in world.server.item_service.items
    assert world.server.item_service.find_item(source.id) is source
    assert source.ruleState == {"variables": {"kept": 7}}

    child = await invoke(world, actor, root, row(moved, source.id).action)
    properties = await invoke(world, actor, root, row(child, "edit").action)
    editor = await invoke(world, actor, root, row(properties, "title").action)
    renamed = await invoke(world, actor, root, editor.view.submit, "Prize")
    assert renamed.ok and source.title == "Prize" and root.title == "Machine"
    stale = await invoke(world, actor, root, editor.view.submit, "Overwritten")
    assert not stale.ok and "changed" in stale.message
    assert source.title == "Prize"

    child = await invoke(world, actor, root, properties.view.back)
    destinations = await invoke(world, actor, root, row(child, "remove").action)
    removed = await invoke(world, actor, root, row(destinations, "inventory").action)
    assert removed.ok
    assert source.parentItemId is None and source.carrierId == actor.id
    assert world.server.item_service.items[source.id] is source
    assert source.ruleState == {"variables": {"kept": 7}}


async def test_author_creates_nested_contents_from_types_and_presets(world):
    actor = world.join("author")
    root = place(world, actor)
    listing = await invoke(world, actor, root, {"id": "contents.list"})
    types = await invoke(world, actor, root, row(listing, "create").action)
    assert any(entry.id.startswith("preset:") for entry in types.view.rows)
    created = await invoke(world, actor, root, row(types, "widget").action)
    assert created.ok
    [child] = world.server.item_service.children(root.id)
    child_menu = await invoke(world, actor, root, row(created, child.id).action)
    nested = await invoke(world, actor, root, row(child_menu, "contents").action)
    nested_types = await invoke(world, actor, root, row(nested, "create").action)
    preset = next(
        entry for entry in nested_types.view.rows if entry.id.startswith("preset:")
    )
    saved = await invoke(world, actor, root, preset.action)
    assert saved.ok
    [grandchild] = world.server.item_service.children(child.id)
    assert grandchild.parentItemId == child.id
    assert grandchild.id not in world.server.item_service.items
    assert root.parentItemId is None
    # A forged move would make the root its own descendant.
    cycle = await invoke(
        world,
        actor,
        root,
        {
            "id": "contents.move",
            "data": {
                "container": grandchild.id,
                "child": root.id,
                "version": str(root.version),
            },
        },
    )
    assert not cycle.ok
    assert root.parentItemId is None


async def test_contents_actions_recheck_permissions_ancestry_and_direct_membership(
    world,
):
    actor = world.join("author")
    stranger = world.join("stranger", permissions={"item.use", "item.edit.own"})
    root = place(world, actor)
    child = place(world, actor, title="Child", parent=root)
    elsewhere = place(world, actor, title="Other container")
    secret = place(world, actor, title="Other child", parent=elsewhere)
    denied = await invoke(world, stranger, root, {"id": "contents.list"})
    assert not denied.ok and "permission" in denied.message
    wrong_path = await invoke(
        world, actor, root, {"id": "contents.list", "data": {"container": elsewhere.id}}
    )
    assert not wrong_path.ok and "inside" in wrong_path.message
    wrong_child = await invoke(
        world, actor, root, {"id": "contents.child", "data": {"child": secret.id}}
    )
    assert not wrong_child.ok and "contents" in wrong_child.message

    listing = await invoke(world, actor, root, {"id": "contents.list"})
    opened = await invoke(world, actor, root, row(listing, child.id).action)
    nested = row(opened, "contents").action
    child.parentItemId = elsewhere.id
    world.server.item_service.add_item(child)
    stale = await invoke(world, actor, root, nested)
    assert not stale.ok and "inside" in stale.message
    actor.permissions.clear()
    revoked = await invoke(world, actor, root, {"id": "contents.list"})
    assert not revoked.ok


async def test_stale_move_does_not_move_a_changed_item(world):
    actor = world.join("author")
    root = place(world, actor)
    source = place(world, actor, title="Source")
    picker = await invoke(world, actor, root, {"id": "contents.pick"})
    offered = row(picker, source.id).action
    source.version += 1
    refused = await invoke(world, actor, root, offered)
    assert not refused.ok and "changed" in refused.message
    assert source.parentItemId is None and source.id in world.server.item_service.items


async def test_contained_property_choices_and_relative_adjustments_use_shared_constraints(
    world,
):
    actor = world.join("author")
    root = place(world, actor)
    child = place(world, actor, title="Child", parent=root)
    properties = await invoke(
        world,
        actor,
        root,
        {
            "id": "contents.properties",
            "data": {"child": child.id},
        },
    )
    enabled = await invoke(world, actor, root, row(properties, "enabled").action)
    assert enabled.ok
    assert enabled.view.focus == str(child.params["enabled"]).lower()
    changed = await invoke(world, actor, root, row(enabled, "false").action)
    assert changed.ok and child.params["enabled"] is False
    previous = child.params["useCooldownMs"]
    adjusted = await invoke(
        world, actor, root, row(changed, "useCooldownMs").adjust, "next"
    )
    assert adjusted.ok and child.params["useCooldownMs"] == previous + 100
    assert adjusted.message == str(previous + 100)
    invalid = await invoke(
        world,
        actor,
        root,
        {
            "id": "contents.set",
            "data": {
                "child": child.id,
                "field": "useCooldownMs",
                "version": str(child.version),
            },
        },
        "-100",
    )
    assert not invalid.ok and child.params["useCooldownMs"] == previous + 100

    clock = place(world, actor, "clock", "Clock", parent=root)
    properties = await invoke(
        world,
        actor,
        root,
        {
            "id": "contents.properties",
            "data": {"child": clock.id},
        },
    )
    choices = await invoke(world, actor, root, row(properties, "timeZone").action)
    assert choices.ok and choices.view.focus == clock.params["timeZone"]
    selected = await invoke(world, actor, root, row(choices, "Europe/London").action)
    assert selected.ok and clock.params["timeZone"] == "Europe/London"


async def test_nested_rules_and_variables_use_the_child_and_reject_a_moved_target(
    world,
):
    actor = world.join("author")
    root = place(world, actor)
    child = place(world, actor, title="Child", parent=root)
    opened = await invoke(
        world, actor, root, {"id": "contents.child", "data": {"child": child.id}}
    )
    rules = await invoke(world, actor, root, row(opened, "rules").action)
    assert rules.ok and rules.view.title == "Rules"
    draft = await invoke(world, actor, root, row(rules, "add").action)
    assert draft.ok and draft.view.title == "Edit rule"
    assert actor.rules_editor["itemId"] == child.id
    assert actor.item_session.item_id == root.id
    variables = await invoke(world, actor, root, row(opened, "variables").action)
    assert variables.ok and variables.view.title == "Variables"
    assert actor.rules_editor["itemId"] == child.id
    old_action = row(rules, "add").action
    child.parentItemId = None
    world.server.item_service.add_item(child)
    refused = await invoke(world, actor, root, old_action)
    assert not refused.ok and "contents" in refused.message
    assert not root.params["rules"] and not child.params["rules"]


async def test_author_sets_depleted_stock_restocks_and_returns_to_unlimited(world):
    actor = world.join("author")
    root = place(world, actor)
    child = place(world, actor, title="Source", parent=root)
    child.quantity = 7
    child.ruleState = {"variables": {"kept": 3}}
    menu = await invoke(
        world, actor, root, {"id": "contents.child", "data": {"child": child.id}}
    )
    assert row(menu, "stock").label == "Stock, Unlimited"
    version = child.version
    for written, accepted, expected in (
        ("0", "0", 0),
        ("12", "12", 12),
        (" unlimited ", "Unlimited", None),
    ):
        editor = await invoke(world, actor, root, row(menu, "stock").action)
        assert editor.ok and editor.view.kind == "text"
        assert editor.view.title == "Stock" and editor.view.maxLength == 20
        menu = await invoke(world, actor, root, editor.view.submit, written)
        assert menu.ok and menu.message == accepted
        assert row(menu, "stock").label == f"Stock, {accepted}"
        assert child.stock == expected and child.quantity == 7
        assert child.ruleState == {"variables": {"kept": 3}}
        version += 1
        assert child.version == version and child.updatedBy == actor.user_id


async def test_invalid_stock_and_update_throttle_leave_stock_and_revision_intact(world):
    actor = world.join("author")
    root = place(world, actor)
    child = place(world, actor, parent=root)
    menu = await invoke(
        world, actor, root, {"id": "contents.child", "data": {"child": child.id}}
    )
    editor = await invoke(world, actor, root, row(menu, "stock").action)
    version = child.version
    for value in ("-1", "1.5", "1e3", "+1", "", "unknown", "١", "9" * 21):
        refused = await invoke(world, actor, root, editor.view.submit, value)
        assert not refused.ok
        assert child.stock is None and child.version == version
    world.server.rate_limits["item_updates"] = (1, 10000)
    accepted = await invoke(world, actor, root, editor.view.submit, "4")
    assert accepted.ok and child.stock == 4
    fresh_editor = await invoke(world, actor, root, row(accepted, "stock").action)
    throttled = await invoke(world, actor, root, fresh_editor.view.submit, "5")
    assert not throttled.ok and "quickly" in throttled.message
    assert child.stock == 4 and child.version == version + 1


async def test_stock_submit_rechecks_revision_membership_and_authorization(world):
    actor = world.join("author")
    root = place(world, actor)
    child = place(world, actor, parent=root)
    menu = await invoke(
        world, actor, root, {"id": "contents.child", "data": {"child": child.id}}
    )
    editor = await invoke(world, actor, root, row(menu, "stock").action)
    child.version += 1
    stale = await invoke(world, actor, root, editor.view.submit, "3")
    assert not stale.ok and "changed" in stale.message
    assert child.stock is None
    editor = await invoke(world, actor, root, row(menu, "stock").action)
    child.parentItemId = None
    world.server.item_service.add_item(child)
    moved = await invoke(world, actor, root, editor.view.submit, "3")
    assert not moved.ok and child.stock is None
    child.parentItemId = root.id
    world.server.item_service.add_item(child)
    actor.permissions.remove("item.edit.any")
    actor.permissions.remove("item.edit.own")
    denied = await invoke(world, actor, root, editor.view.submit, "3")
    assert not denied.ok and child.stock is None
