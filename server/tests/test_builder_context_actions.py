"""World Builder context actions are revalidated against live targets and grants."""

import json

import pytest

from app.protocol_models.context_actions import (
    ContextActionResultPacket,
)
from app.protocol_models.player import WorldReadoutResultPacket
from app.protocol_models.spaces import NamedRegion, WallDoor, WallStructure
from app.builder_catalog import builder_menu


async def project(world, actor, target_id):
    await world.server._handle_message(
        actor,
        json.dumps(
            {
                "type": "world_readout",
                "requestId": "read",
                "kind": "landmarks",
            }
        ),
    )
    readout = world.transport.last_packet_of_type(actor, WorldReadoutResultPacket)
    row = next(entry for entry in readout.entries if entry.id == target_id)
    return row.actions[0].executor.action.data


async def apply(world, actor, target_id, data, request_id="apply"):
    await world.server._handle_message(
        actor,
        json.dumps(
            {
                "type": "context_action",
                "requestId": request_id,
                "targetKind": "builder",
                "targetId": target_id,
                "action": {"id": "builder.open", "data": data},
            }
        ),
    )
    return world.transport.last_packet_of_type(actor, ContextActionResultPacket)


async def test_world_issues_root_action_uses_current_builder_grant(world):
    actor = world.join("Builder", permissions={"world.platform.edit"})
    offer = next(
        row for row in builder_menu(actor.permissions) if row["id"] == "worldIssues"
    )
    executor = offer["executor"]
    assert executor["kind"] == "interaction"
    packet = {
        "type": "context_action",
        "requestId": "issues",
        "targetKind": "builder",
        "targetId": offer["id"],
        "action": executor["action"],
    }
    await world.server._handle_message(actor, json.dumps(packet))
    result = world.transport.last_packet_of_type(actor, ContextActionResultPacket)
    assert result.ok and result.requestId == "issues"
    assert result.readout.title == offer["label"]
    assert result.readout.lines == ["No world issues found."]

    actor.permissions.clear()
    await world.server._handle_message(actor, json.dumps(packet))
    denied = world.transport.last_packet_of_type(actor, ContextActionResultPacket)
    assert not denied.ok and denied.readout is None


@pytest.mark.asyncio
async def test_builder_action_returns_local_editor_adapter_for_live_entity(world):
    actor = world.join("Builder", permissions={"world.structure.edit"})
    region = NamedRegion(
        id="desk",
        name="Desk",
        startZ=0,
        endZ=0,
        startX=2,
        startY=2,
        endX=3,
        endY=3,
    )
    world.server.region_service.regions[region.id] = region

    action_data = await project(world, actor, region.id)
    result = await apply(world, actor, region.id, action_data)

    assert result.ok and result.message == ""
    assert result.next.adapter == "builder.open"
    assert result.next.data == {"kind": "region", "parent": ""}


@pytest.mark.asyncio
async def test_builder_action_rejects_stale_entity_and_revoked_permission(world):
    actor = world.join("Builder", permissions={"world.structure.edit"})
    region = NamedRegion(
        id="desk",
        name="Desk",
        startZ=0,
        endZ=0,
        startX=2,
        startY=2,
        endX=3,
        endY=3,
    )
    world.server.region_service.regions[region.id] = region
    action_data = await project(world, actor, region.id)
    del world.server.region_service.regions[region.id]
    missing = await apply(world, actor, region.id, action_data)
    assert not missing.ok and missing.next is None

    world.server.region_service.regions[region.id] = region
    actor.permissions = set()
    revoked = await apply(world, actor, region.id, action_data)
    assert not revoked.ok and revoked.next is None


@pytest.mark.asyncio
async def test_builder_action_rejects_malformed_and_wrong_door_parent(world):
    actor = world.join("Builder", permissions={"world.structure.edit"})
    malformed = await apply(
        world, actor, "id", {"kind": "region", "parent": "", "extra": "x"}
    )
    assert not malformed.ok
    wrong_kind = await apply(world, actor, "id", {"kind": "unknown", "parent": ""})
    assert not wrong_kind.ok
    world.server.structure_service.structures["lobby"] = WallStructure(
        id="lobby",
        title="Lobby",
        startZ=0,
        endZ=0,
        startX=0,
        startY=8,
        orientation="horizontal",
        length=4,
        doors=[WallDoor(id="front", offset=1, z=0, title="Front")],
    )
    wrong_parent = await apply(
        world, actor, "front", {"kind": "door", "parent": "other-wall"}
    )
    assert not wrong_parent.ok
