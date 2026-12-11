"""Generic item management descriptors and operations share authoritative handlers."""

import json
import pytest

from app.models import ItemActionResultPacket, ItemInteractionResultPacket
from app.command_palette import project
from app.protocol_models.commands import CommandMenuRequestPacket


def place(world, actor, kind="widget", **values):
    """Place one real item with explicit test state."""
    item = world.server.item_service.default_item(actor, kind)
    for key, value in values.items():
        setattr(item, key, value)
    world.server.item_service.add_item(item)
    return item


async def invoke(world, actor, item, action, value=None, session_id=None):
    """Send an opaque action and return its correlated interaction response."""
    await world.server._handle_message(
        actor,
        json.dumps(
            {
                "type": "item_interaction",
                "itemId": item.id,
                "requestId": "management-test",
                "action": action.model_dump()
                if hasattr(action, "model_dump")
                else action,
                "value": value,
                **({"sessionId": session_id} if session_id else {}),
            }
        ),
    )
    result = world.transport.last_packet_of_type(actor, ItemInteractionResultPacket)
    assert result.requestId == "management-test"
    return result


def opening(item, operation):
    return {
        "id": "management.open",
        "data": {
            "action": operation,
            "version": str(item.version),
            "quantity": str(item.quantity),
        },
    }


def test_descriptors_define_management_and_explicit_execution(world):
    actor = world.join("Author")
    item = place(world, actor)
    offers = {
        row.id: row for row in world.server.item_runtime.available_actions(actor, item)
    }
    assert offers["delete"].management
    assert offers["delete"].executor.kind == "interaction"
    assert offers["delete"].executor.restoreMenuOnCancel
    assert offers["contents"].executor.action.id == "contents.list"
    assert offers["rules"].executor.action.data == {"fresh": "1"}
    assert offers["inspect"].executor.kind == "client"
    assert offers["inspect"].executor.adapter == "inspect"


async def test_delete_confirmation_works_without_use_permission_and_records_once(world):
    actor = world.join("Author", permissions={"item.delete.own"})
    item = place(world, actor)
    opened = await invoke(world, actor, item, opening(item, "delete"))
    assert opened.ok and opened.view.kind == "confirm"
    assert opened.sessionId
    result = await invoke(
        world, actor, item, opened.view.submit, session_id=opened.sessionId
    )
    assert result.ok and result.close and result.recordMessage
    assert "deleted" in result.message
    assert item.id not in world.server.item_service.items
    assert world.transport.packets_of_type(actor, ItemActionResultPacket) == []


async def test_duplicate_uses_shared_operation_and_sends_one_correlated_result(world):
    actor = world.join("Author", permissions={"item.create"})
    item = place(world, actor)
    result = await invoke(world, actor, item, opening(item, "duplicate"))
    assert result.ok and result.close and result.recordMessage
    assert len(world.server.item_service.items) == 2
    assert world.transport.packets_of_type(actor, ItemActionResultPacket) == []


async def test_management_refuses_forged_stale_and_revoked_choices(world):
    actor = world.join("Author")
    item = place(world, actor)
    forged = await invoke(world, actor, item, {"id": "management.confirm"})
    assert not forged.ok and item.id in world.server.item_service.items
    opened = await invoke(world, actor, item, opening(item, "delete"))
    item.version += 1
    stale = await invoke(
        world, actor, item, opened.view.submit, session_id=opened.sessionId
    )
    assert not stale.ok and "changed" in stale.message
    opened = await invoke(world, actor, item, opening(item, "delete"))
    actor.permissions.clear()
    revoked = await invoke(
        world, actor, item, opened.view.submit, session_id=opened.sessionId
    )
    assert not revoked.ok and item.id in world.server.item_service.items


async def test_cancel_is_empty_terminal_feedback_without_mutation(world):
    actor = world.join("Author")
    item = place(world, actor)
    opened = await invoke(world, actor, item, opening(item, "delete"))
    cancelled = await invoke(
        world, actor, item, opened.view.back, session_id=opened.sessionId
    )
    assert cancelled.ok and cancelled.close and cancelled.message == ""
    assert not cancelled.recordMessage and item.id in world.server.item_service.items


async def test_unfamiliar_whiteboard_action_opens_the_existing_generic_view(world):
    actor = world.join("Player", permissions={"item.use"})
    item = place(world, actor, "whiteboard")
    offer = next(
        row
        for row in world.server.item_runtime.available_actions(actor, item)
        if row.id == "read_messages"
    )
    assert offer.executor.kind == "interaction" and offer.executor.action.id == "read"
    opened = await invoke(world, actor, item, offer.executor.action)
    assert opened.ok and opened.view.id == "messages"
    actor.x += 5
    assert not any(
        row.id == "read_messages"
        for row in world.server.item_runtime.available_actions(actor, item)
    )


async def test_transfer_projects_active_accounts_and_confirms_before_mutation(world):
    actor = world.join("Author", permissions={"item.transfer.own"})
    account = world.server.auth_service.register("Friend", "password99")
    item = place(world, actor)
    opened = await invoke(world, actor, item, opening(item, "transfer"))
    assert opened.ok and opened.view.kind == "list"
    target = next(row for row in opened.view.rows if row.id == account.user.id)
    assert "offline" in target.label
    confirmation = await invoke(
        world, actor, item, target.action, session_id=opened.sessionId
    )
    assert confirmation.ok and confirmation.view.kind == "confirm"
    assert item.createdBy == actor.user_id
    completed = await invoke(
        world, actor, item, confirmation.view.submit, session_id=confirmation.sessionId
    )
    assert completed.ok and completed.close and completed.recordMessage
    assert item.createdBy == account.user.id
    assert world.transport.packets_of_type(actor, ItemActionResultPacket) == []


async def test_hand_uses_generic_quantity_and_shared_partial_handoff(world):
    actor = world.join("Author", permissions={"item.pickup_drop.own"})
    account = world.server.auth_service.register("Friend", "password99")
    friend = world.join(
        "Friend", user_id=account.user.id, x=21, permissions={"item.pickup_drop.any"}
    )
    item = place(world, actor, quantity=5, stackable=True, carrierId=actor.id)
    opened = await invoke(world, actor, item, opening(item, "hand"))
    target = next(row for row in opened.view.rows if row.id == friend.user_id)
    quantity = await invoke(
        world, actor, item, target.action, session_id=opened.sessionId
    )
    assert quantity.ok and quantity.view.kind == "text" and quantity.view.value == "5"
    refused = await invoke(
        world,
        actor,
        item,
        quantity.view.submit,
        value="9",
        session_id=quantity.sessionId,
    )
    assert not refused.ok and not refused.close and item.quantity == 5
    completed = await invoke(
        world,
        actor,
        item,
        quantity.view.submit,
        value="2",
        session_id=quantity.sessionId,
    )
    assert completed.ok and completed.recordMessage
    [received] = world.server.item_service.find_carried_items(friend.id)
    assert received.quantity == 2 and received.createdBy == actor.user_id
    assert item.quantity == 3 and item.carrierId == actor.id
    assert world.transport.packets_of_type(actor, ItemActionResultPacket) == []


async def test_hand_rechecks_target_position_before_quantity_commit(world):
    actor = world.join("Author")
    account = world.server.auth_service.register("Friend", "password99")
    friend = world.join("Friend", user_id=account.user.id, x=21)
    item = place(world, actor, quantity=5, stackable=True, carrierId=actor.id)
    opened = await invoke(world, actor, item, opening(item, "hand"))
    target = next(row for row in opened.view.rows if row.id == friend.user_id)
    quantity = await invoke(
        world, actor, item, target.action, session_id=opened.sessionId
    )
    friend.x = 40
    result = await invoke(
        world,
        actor,
        item,
        quantity.view.submit,
        value="2",
        session_id=quantity.sessionId,
    )
    assert not result.ok and not result.recordMessage
    assert item.quantity == 5 and item.carrierId == actor.id
    assert world.server.item_service.find_carried_items(friend.id) == []


async def test_old_session_submission_cannot_close_the_replacement_confirmation(world):
    actor = world.join("Author")
    item = place(world, actor)
    first = await invoke(world, actor, item, opening(item, "delete"))
    latest = await invoke(world, actor, item, opening(item, "delete"))
    assert latest.sessionId != first.sessionId
    old_open = await invoke(
        world, actor, item, opening(item, "delete"), session_id=first.sessionId
    )
    assert not old_open.ok and actor.item_session.id == latest.sessionId
    stale = await invoke(
        world, actor, item, first.view.submit, session_id=first.sessionId
    )
    assert not stale.ok and actor.item_session.id == latest.sessionId
    completed = await invoke(
        world, actor, item, latest.view.submit, session_id=latest.sessionId
    )
    assert completed.ok and item.id not in world.server.item_service.items


async def test_open_rejects_changed_quantity_without_an_authored_version_change(world):
    actor = world.join("Author")
    item = place(world, actor, quantity=5, stackable=True)
    offered = opening(item, "delete")
    item.quantity = 4
    result = await invoke(world, actor, item, offered)
    assert not result.ok and "changed" in result.message
    assert item.id in world.server.item_service.items


async def test_open_rechecks_quantity_after_awaited_session_cleanup(world, monkeypatch):
    actor = world.join("Author")
    item = place(world, actor, quantity=5, stackable=True)
    runtime = world.server.item_runtime
    await runtime.item_sessions.open(actor, item.id, "interaction")
    cleanup = runtime.release_item_session

    async def other_writer_during_cleanup(client, session):
        await cleanup(client, session)
        item.quantity = 4

    monkeypatch.setattr(runtime, "release_item_session", other_writer_during_cleanup)
    result = await invoke(world, actor, item, opening(item, "delete"))
    assert not result.ok and "changed" in result.message
    assert item.id in runtime.items and actor.item_management is None


async def test_empty_target_list_explains_itself(world):
    actor = world.join("Author", permissions={"item.transfer.own"})
    item = place(world, actor)
    opened = await invoke(world, actor, item, opening(item, "transfer"))
    assert opened.ok and opened.view.title == "Users"
    assert opened.view.rows == [] and opened.view.message == "No users available."


async def test_generic_duplicate_spends_the_shared_budget_once(world):
    world.server.rate_limits["item_changes"] = (1, 100_000)
    actor = world.join("Author", permissions={"item.create"})
    item = place(world, actor)
    assert (await invoke(world, actor, item, opening(item, "duplicate"))).ok
    refused = await invoke(world, actor, item, opening(item, "duplicate"))
    assert not refused.ok and "quickly" in refused.message
    assert len(world.server.item_service.items) == 2


@pytest.mark.parametrize("operation", ["hand", "transfer"])
async def test_old_target_submission_cannot_apply_to_newly_selected_recipient(
    world, operation
):
    actor = world.join("Author")
    friends = []
    for name in ("Friend", "Other"):
        account = world.server.auth_service.register(name, "password99")
        friends.append(world.join(name, user_id=account.user.id, x=21))
    item = place(world, actor, quantity=4, stackable=True, carrierId=actor.id)
    opened = await invoke(world, actor, item, opening(item, operation))
    first_row = next(row for row in opened.view.rows if row.id == friends[0].user_id)
    first = await invoke(
        world, actor, item, first_row.action, session_id=opened.sessionId
    )
    targets = await invoke(
        world, actor, item, first.view.back, session_id=first.sessionId
    )
    other_row = next(row for row in targets.view.rows if row.id == friends[1].user_id)
    other = await invoke(
        world, actor, item, other_row.action, session_id=targets.sessionId
    )
    assert other.ok
    refused = await invoke(
        world, actor, item, first.view.submit, value="1", session_id=first.sessionId
    )
    assert not refused.ok and "changed" in refused.message
    assert (
        item.createdBy == actor.user_id
        and item.carrierId == actor.id
        and item.quantity == 4
    )
    assert all(
        world.server.item_service.find_carried_items(friend.id) == []
        for friend in friends
    )


def test_management_and_property_commands_only_project_ground_targets(world):
    actor = world.join("Author")
    request = CommandMenuRequestPacket(
        type="command_menu",
        requestId="scope",
        supportedIds=["openItemManagement", "editItem", "inspectItem"],
    )

    def offered():
        return {row["id"] for row in project(world.server, actor, request).actions}

    assert offered() == set()
    held = place(world, actor, carrierId=actor.id)
    assert offered() == set()
    ground = place(world, actor)
    expected = {"openItemManagement", "editItem", "inspectItem"}
    assert offered() == expected
    world.server.item_service.remove_item(held.id)
    assert offered() == expected
    world.server.item_service.remove_item(ground.id)
    actor.permissions = {"item.use"}
    place(world, actor, "whiteboard")
    assert offered() == {"openItemManagement", "inspectItem"}
