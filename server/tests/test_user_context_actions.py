"""User context actions are projected and revalidated by current grid state."""

import json

import pytest

from app.protocol_models.context_actions import (
    ContextActionResultPacket,
    ContextActionsResultPacket,
)
from app.models import TeleportTransitionPacket


async def query_actions(world, actor, target_id, request_id="menu"):
    await world.server._handle_message(
        actor,
        json.dumps(
            {
                "type": "context_actions",
                "requestId": request_id,
                "targetKind": "user",
                "targetId": target_id,
            }
        ),
    )
    return world.transport.last_packet_of_type(actor, ContextActionsResultPacket)


async def apply_teleport(world, actor, target_id, request_id="apply"):
    await world.server._handle_message(
        actor,
        json.dumps(
            {
                "type": "context_action",
                "requestId": request_id,
                "targetKind": "user",
                "targetId": target_id,
                "action": {"id": "teleport", "data": {}},
            }
        ),
    )
    return world.transport.last_packet_of_type(actor, ContextActionResultPacket)


@pytest.mark.asyncio
async def test_user_actions_are_projected_for_a_live_target(world):
    actor = world.join("Actor", x=5, y=5, permissions={"chat.send"})
    target = world.join("Target", x=10, y=10)

    result = await query_actions(world, actor, target.id)

    assert (result.requestId, result.targetKind, result.targetId) == (
        "menu",
        "user",
        target.id,
    )
    assert [action.id for action in result.actions] == [
        "mute",
        "unmute",
        "teleport",
        "message",
    ]
    teleport = next(action for action in result.actions if action.id == "teleport")
    assert teleport.executor.kind == "interaction"
    assert teleport.executor.action.id == "teleport"
    assert teleport.executor.action.data == {}
    assert result.defaultActionId == "teleport"
    assert result.defaultDenial is None


@pytest.mark.asyncio
@pytest.mark.parametrize("change", ["left", "replaced", "same_square"])
async def test_user_teleport_rechecks_exact_target_at_submission(world, change):
    actor = world.join("Actor", x=5, y=5)
    target = world.join("Target", x=10, y=10)
    projected = await query_actions(world, actor, target.id)
    assert "teleport" in [action.id for action in projected.actions]

    if change == "left":
        world.server.clients.pop(target.websocket)
    elif change == "replaced":
        world.server.clients.pop(target.websocket)
        replacement = world.join(target.nickname, x=10, y=10, user_id=target.user_id)
        assert replacement.id != target.id
    else:
        target.x, target.y, target.z = actor.x, actor.y, actor.z

    result = await apply_teleport(world, actor, target.id)

    assert not result.ok and result.message
    assert not world.server.item_runtime.is_teleporting(actor)
    assert world.transport.packets_of_type(actor, TeleportTransitionPacket) == []
    assert (actor.x, actor.y, actor.z) == (5, 5, 0)
