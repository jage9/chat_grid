"""Queued administrative actions use committed grants, accounts and correlation."""

import asyncio
import json

import pytest

from app.protocol_models.administration import AdminActionResultPacket


@pytest.mark.parametrize(
    "kind,permission,action",
    [
        ("admin_user_ban", "user.ban_unban", "user_ban"),
        ("admin_user_unban", "user.ban_unban", "user_unban"),
        ("admin_user_delete", "account.delete.any", "user_delete"),
        ("admin_users_list", "user.list", "user_list"),
    ],
)
async def test_admin_request_rechecks_committed_grants_after_checkpoint(
    world, kind, permission, action
):
    auth = world.server.auth_service
    auth.create_role("operator")
    auth.set_role_permission("operator", permission, True)
    account = auth.register("operator", "password99", role="operator").user
    target = auth.register("target", "password99", role="user").user
    if kind == "admin_user_unban":
        auth.set_user_status(target.username, "disabled")
    before = auth.get_user_by_id(target.id)
    actor = world.join("Operator", user_id=account.id, permissions={permission})
    packet = {"type": kind, "requestId": "queued-admin"}
    if kind != "admin_users_list":
        packet["userId"] = target.id
    async with world.server._world_gate.operation(exclusive=True):
        task = asyncio.create_task(
            world.server._handle_message(actor, json.dumps(packet))
        )
        await asyncio.sleep(0)
        assert not task.done()
        auth.set_role_permission("operator", permission, False)
        # Do not update the connection cache: the domain must read committed grants.
        assert permission in actor.permissions
    await task
    result = world.transport.last_packet_of_type(actor, AdminActionResultPacket)
    assert not result.ok and result.action == action
    assert result.requestId == "queued-admin"
    assert auth.get_user_by_id(target.id) == before
    assert permission not in actor.permissions
