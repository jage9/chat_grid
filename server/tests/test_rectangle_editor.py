"""Public builder projections and revision-bound semantic rectangle edits."""

import json

import pytest

from app.models import (
    PlatformActionResultPacket,
    PlatformUpsertPacket,
    RegionActionResultPacket,
)
from app.rectangle_editor import public_entity
from app.world_restore import public_world


async def test_platform_new_returns_server_defaults_and_has_no_world_side_effect(world):
    actor = world.join("Builder", x=8, y=9, z=40)
    before = world.server.platform_service.dump_state()
    await world.server._handle_message(
        actor, json.dumps({"type": "platform_new", "requestId": "draft"})
    )
    reply = world.transport.last_packet_of_type(actor, PlatformActionResultPacket)
    assert reply.ok and reply.requestId == "draft"
    assert reply.draft["startX"] == reply.draft["endX"] == 8
    assert reply.draft["startY"] == reply.draft["endY"] == 9
    assert reply.draft["z"] == 40
    assert reply.draft["footstepSet"] == "default"
    assert reply.draft["teleportable"] is True
    assert (
        next(row for row in reply.fields if row["id"] == "name")["value"]
        == reply.draft["name"]
    )
    assert world.server.platform_service.dump_state() == before
    visitor = world.join("Visitor", permissions=set())
    await world.server._handle_message(
        visitor, json.dumps({"type": "platform_new", "requestId": "denied"})
    )
    denied = world.transport.last_packet_of_type(visitor, PlatformActionResultPacket)
    assert not denied.ok and denied.draft is None


@pytest.mark.parametrize(
    "kind,permission",
    [("platform", "world.platform.edit"), ("region", "world.structure.edit")],
)
async def test_environment_priority_uses_shared_limits_and_rechecks_permission(
    world, kind, permission
):
    actor = world.join("Builder", permissions={permission})
    entity = (
        world.server.platform_service.platforms["ground"]
        if kind == "platform"
        else world.server.region_service.add_region(actor)
    )

    def current():
        return (
            world.server.platform_service.platforms[entity.id]
            if kind == "platform"
            else world.server.region_service.regions[entity.id]
        )

    async def adjust(**values):
        await world.server._handle_message(
            actor,
            json.dumps(
                dict(
                    type=f"{kind}_update",
                    **{f"{kind}Id": entity.id},
                    field="environmentPriority",
                    **values,
                )
            ),
        )
        return world.transport.last_packet_of_type(
            actor,
            PlatformActionResultPacket
            if kind == "platform"
            else RegionActionResultPacket,
        )

    opened = public_entity(world.server, current()).editor
    field = next(row for row in opened.fields if row["id"] == "environmentPriority")
    assert field["range"] == {"min": -1000, "max": 1000, "step": 1, "anchor": 0}
    assert (await adjust(expectedRevision=opened.revision, operation="next")).ok
    assert current().environmentPriority == 1
    stale = await adjust(expectedRevision=opened.revision, value=9)
    assert not stale.ok and current().environmentPriority == 1
    latest = public_entity(world.server, current()).editor
    assert not (await adjust(expectedRevision=latest.revision, value=1001)).ok
    actor.permissions = set()
    assert not (await adjust(expectedRevision=latest.revision, operation="next")).ok
    assert current().environmentPriority == 1


@pytest.mark.asyncio
async def test_platform_field_rejects_stale_revision_and_returns_current_controls(
    world,
):
    actor = world.join("Builder")
    platform = next(iter(world.server.platform_service.platforms.values()))
    before = public_entity(world.server, platform).editor
    assert before is not None
    await world.server._handle_message(
        actor,
        json.dumps(
            dict(
                type="platform_update",
                platformId=platform.id,
                field="name",
                value="Renamed",
                expectedRevision=before.revision,
            )
        ),
    )
    assert world.transport.last_packet_of_type(actor, PlatformActionResultPacket).ok
    await world.server._handle_message(
        actor,
        json.dumps(
            dict(
                type="platform_update",
                platformId=platform.id,
                field="endX",
                value=45,
                expectedRevision=before.revision,
            )
        ),
    )
    assert not world.transport.last_packet_of_type(actor, PlatformActionResultPacket).ok
    latest = world.transport.last_packet_of_type(actor, PlatformUpsertPacket).platform
    assert latest.name == "Renamed" and latest.endX == platform.endX
    assert latest.editor is not None and latest.editor.revision != before.revision


@pytest.mark.asyncio
async def test_region_absolute_geometry_and_slide_use_the_projected_limits(world):
    actor = world.join("Builder", x=2, y=2)
    region = world.server.region_service.add_region(actor)
    for field, value in [("endX", 5), ("slideX", 4)]:
        current = world.server.region_service.regions[region.id]
        editor = public_entity(world.server, current).editor
        assert editor is not None
        await world.server._handle_message(
            actor,
            json.dumps(
                dict(
                    type="region_update",
                    regionId=region.id,
                    field=field,
                    value=value,
                    expectedRevision=editor.revision,
                )
            ),
        )
        assert world.transport.last_packet_of_type(actor, RegionActionResultPacket).ok
    current = world.server.region_service.regions[region.id]
    assert (current.startX, current.endX) == (4, 7)
    editor = public_entity(world.server, current).editor
    assert editor is not None
    await world.server._handle_message(
        actor,
        json.dumps(
            dict(
                type="region_update",
                regionId=region.id,
                field="startX",
                value=8,
                expectedRevision=editor.revision,
            )
        ),
    )
    assert not world.transport.last_packet_of_type(actor, RegionActionResultPacket).ok
    assert world.server.region_service.regions[region.id] == current


@pytest.mark.asyncio
async def test_relative_rectangle_steps_use_live_projected_bounds_and_revision(world):
    actor = world.join("Builder", x=2, y=2)
    region = world.server.region_service.add_region(actor)
    current = world.server.region_service.regions[region.id]
    editor = public_entity(world.server, current).editor
    assert editor is not None
    await world.server._handle_message(
        actor,
        json.dumps(
            dict(
                type="region_update",
                regionId=region.id,
                field="endX",
                value=5,
                expectedRevision=editor.revision,
            )
        ),
    )
    assert world.transport.last_packet_of_type(actor, RegionActionResultPacket).ok
    changed = world.server.region_service.regions[region.id]
    editor = public_entity(world.server, changed).editor
    assert editor is not None
    stale_revision = editor.revision

    await world.server._handle_message(
        actor,
        json.dumps(
            dict(
                type="region_update",
                regionId=region.id,
                field="slideX",
                operation="next",
                expectedRevision=editor.revision,
            )
        ),
    )
    assert world.transport.last_packet_of_type(actor, RegionActionResultPacket).ok
    moved = world.server.region_service.regions[region.id]
    assert (moved.startX, moved.endX) == (3, 6)

    # The first projected bound limited startX to endX=5. After the live end
    # changed, an intent based on the old projection is rejected before resolve.
    await world.server._handle_message(
        actor,
        json.dumps(
            dict(
                type="region_update",
                regionId=region.id,
                field="startX",
                operation="next",
                expectedRevision=stale_revision,
            )
        ),
    )
    assert not world.transport.last_packet_of_type(actor, RegionActionResultPacket).ok
    assert world.server.region_service.regions[region.id] == moved


@pytest.mark.asyncio
async def test_platform_relative_boolean_step_uses_live_value_and_revision(world):
    actor = world.join("Builder")
    platform = next(iter(world.server.platform_service.platforms.values()))
    editor = public_entity(world.server, platform).editor
    assert editor is not None
    await world.server._handle_message(
        actor,
        json.dumps(
            dict(
                type="platform_update",
                platformId=platform.id,
                field="teleportable",
                operation="next",
                expectedRevision=editor.revision,
            )
        ),
    )
    changed = world.server.platform_service.platforms[platform.id]
    assert not changed.teleportable
    editor = public_entity(world.server, changed).editor
    assert editor is not None
    await world.server._handle_message(
        actor,
        json.dumps(
            dict(
                type="platform_update",
                platformId=platform.id,
                field="teleportable",
                operation="next",
                expectedRevision="stale",
            )
        ),
    )
    assert not world.transport.last_packet_of_type(actor, PlatformActionResultPacket).ok
    latest = world.transport.last_packet_of_type(actor, PlatformUpsertPacket).platform
    assert latest.teleportable is False


@pytest.mark.asyncio
async def test_platform_update_returns_canonical_value_only_or_normalized_range(world):
    actor = world.join("Builder")
    platform = next(iter(world.server.platform_service.platforms.values()))
    editor = public_entity(world.server, platform).editor
    assert editor is not None
    await world.server._handle_message(
        actor,
        json.dumps(
            dict(
                type="platform_update",
                platformId=platform.id,
                field="teleportable",
                operation="next",
                expectedRevision=editor.revision,
            )
        ),
    )
    result = world.transport.last_packet_of_type(actor, PlatformActionResultPacket)
    assert result.ok and result.message == "off"

    current = world.server.platform_service.platforms[platform.id]
    editor = public_entity(world.server, current).editor
    assert editor is not None
    requested = current.endX + 1
    await world.server._handle_message(
        actor,
        json.dumps(
            dict(
                type="platform_update",
                platformId=platform.id,
                field="startX",
                value=requested,
                expectedRevision=editor.revision,
            )
        ),
    )
    result = world.transport.last_packet_of_type(actor, PlatformActionResultPacket)
    canonical = world.server.platform_service.platforms[platform.id]
    assert result.ok and (canonical.startX, canonical.endX) == (current.endX, requested)
    assert result.message == f"{canonical.startX} to {canonical.endX}"


def test_public_controls_are_transient_and_shared_with_full_world_snapshots(world):
    actor = world.join("Builder")
    world.server.region_service.add_region(actor)
    snapshot = public_world(world.server)
    assert (
        snapshot["platforms"][0]["editor"]["fields"][0]["value"]
        == snapshot["platforms"][0]["name"]
    )
    assert snapshot["regions"][0]["editor"]["fields"][0]["value"] == "Region"
    assert all(
        "editor" not in value for value in world.server.platform_service.dump_state()
    )
    assert all(
        "editor" not in value for value in world.server.region_service.dump_state()
    )
