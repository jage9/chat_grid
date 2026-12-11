"""Correlated administration interactions apply only currently offered account actions."""

import json

import pytest

from app.protocol_models.administration import (
    AdminActionResultPacket,
    AdminRolesListResultPacket,
    AdminUsersListResultPacket,
)


async def interact(world, actor, action, request_id):
    await world.server._handle_message(
        actor,
        json.dumps(
            {
                "type": "admin_interaction",
                "requestId": request_id,
                "action": action.model_dump()
                if hasattr(action, "model_dump")
                else action,
            }
        ),
    )


@pytest.mark.asyncio
async def test_correlated_role_assignment_uses_offered_user_and_role_actions(world):
    auth = world.server.auth_service
    admin = auth.register("rootuser", "password99", role="admin").user
    target = auth.register("member", "password99", role="user").user
    actor = world.join("Admin", user_id=admin.id)

    root_action = next(
        action
        for action in world.server._build_admin_menu_actions_for_client(actor)
        if action.id == "change_user_role"
    )
    await interact(world, actor, root_action.executor.action, "open-users")
    users = world.transport.last_packet_of_type(actor, AdminUsersListResultPacket)
    assert users.requestId == "open-users"
    assert users.operation == "set_role"
    member = next(row for row in users.users if row.id == target.id)

    await interact(world, actor, member.executor.action, "open-roles")
    roles = world.transport.last_packet_of_type(actor, AdminRolesListResultPacket)
    assert roles.requestId == "open-roles"
    assert roles.userId == target.id
    user_role = next(row for row in roles.roles if row.name == "user")
    assert user_role.executor.action.id == "admin.user.assign_role"

    await interact(world, actor, user_role.executor.action, "assign-role")
    result = world.transport.last_packet_of_type(actor, AdminActionResultPacket)
    assert result.requestId == "assign-role" and result.ok
    assert auth.get_user_by_id(target.id).role == "user"


@pytest.mark.asyncio
async def test_offered_ban_action_rechecks_permission_and_status(world):
    auth = world.server.auth_service
    auth.create_role("operator")
    auth.set_role_permission("operator", "user.ban_unban", True)
    operator = auth.register("operator", "password99", role="operator").user
    target = auth.register("member", "password99", role="user").user
    actor = world.join("Operator", user_id=operator.id)
    root_action = next(
        action
        for action in world.server._build_admin_menu_actions_for_client(actor)
        if action.id == "ban_user"
    )
    await interact(world, actor, root_action.executor.action, "ban-list")
    roster = world.transport.last_packet_of_type(actor, AdminUsersListResultPacket)
    member = next(row for row in roster.users if row.id == target.id)
    offered = member.executor.action

    auth.set_role_permission("operator", "user.ban_unban", False)
    await interact(world, actor, offered, "stale-ban")
    result = world.transport.last_packet_of_type(actor, AdminActionResultPacket)
    assert result.requestId == "stale-ban" and not result.ok
    assert auth.get_user_by_id(target.id).status == "active"


@pytest.mark.asyncio
async def test_delete_confirmation_choices_are_server_actions_and_apply_by_id(world):
    auth = world.server.auth_service
    admin = auth.register("rootuser", "password99", role="admin").user
    target = auth.register("member", "password99", role="user").user
    actor = world.join("Admin", user_id=admin.id)
    delete_root = next(
        action
        for action in world.server._build_admin_menu_actions_for_client(actor)
        if action.id == "delete_account"
    )
    await interact(world, actor, delete_root.executor.action, "delete-list")
    roster = world.transport.last_packet_of_type(actor, AdminUsersListResultPacket)
    assert roster.operation == "delete_account"
    member = next(row for row in roster.users if row.id == target.id)
    assert member.executor.adapter == "admin.account-confirm"
    no, yes = member.deleteConfirmation.choices
    assert no.executor.adapter == "admin.cancel"
    assert yes.executor.kind == "interaction"

    await interact(world, actor, yes.executor.action, "delete-confirmed")
    result = world.transport.last_packet_of_type(actor, AdminActionResultPacket)
    assert result.requestId == "delete-confirmed" and result.ok
    assert auth.get_user_by_id(target.id) is None
