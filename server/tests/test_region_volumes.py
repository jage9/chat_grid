"""Region volume models, restore migration and authoring use canonical XYZ bounds."""

import json

import pytest
from pydantic import ValidationError

from app.ambiance_service import AmbianceService
from app.platform_service import PlatformService
from app.protocol_models.spaces import AmbianceRegion, NamedRegion
from app.region_service import RegionService
from app.spatial_volumes import Bounds
from app.protocol_models.common import COORDINATE_LIMIT
from app.builder_authoring import revision
from app.protocol_models.builder import (
    BuilderAuthoringResultPacket,
    RegionActionResultPacket,
)

from .test_ambiance_service import builder, make_service


@pytest.mark.parametrize("kind", [NamedRegion, AmbianceRegion])
def test_canonical_models_require_ordered_signed_xyz_bounds(kind):
    values = dict(
        id="volume",
        name="Volume",
        startX=-4,
        startY=-3,
        startZ=-2,
        endX=5,
        endY=6,
        endZ=7,
    )
    if kind is AmbianceRegion:
        values["soundId"] = "rain"
    region = kind.model_validate(values)
    assert region.bounds() == Bounds(-4, -3, -2, 5, 6, 7)
    assert "floorZ" not in region.model_dump()
    for invalid in (
        {"startZ": 8},
        {"startX": 6},
        {"endY": -4},
        {"startZ": True},
        {"endZ": 1.5},
    ):
        with pytest.raises(ValidationError):
            kind.model_validate({**values, **invalid})
    legacy = {
        key: value for key, value in values.items() if key not in {"startZ", "endZ"}
    }
    with pytest.raises(ValidationError):
        kind.model_validate({**legacy, "floorZ": 0})


def test_named_volume_index_tracks_height_and_vertical_slides():
    service = RegionService(
        state_file=None, grid_size=5, geometry=PlatformService(state_file=None)
    )
    region = service.add_region(builder(x=-2, y=-3, z=-4))
    region = service.update_properties(region.id, {"endZ": 6})
    assert service.at_position(-2, -3, -4) == [region]
    assert service.at_position(-2, -3, 1) == [region]
    assert service.at_position(-2, -3, 1.5) == [region]
    assert service.at_position(-2, -3, 6) == [region]
    assert not service.at_position(-2, -3, 7)
    moved = service.slide_region(region.id, axis="z", delta=1)
    assert (moved.startZ, moved.endZ) == (-3, 7)
    assert not service.at_position(-2, -3, -4)
    assert service.at_position(-2, -3, 7) == [moved]


@pytest.mark.parametrize("ambiance", [False, True])
def test_production_services_allow_unsupported_signed_volumes_but_bound_vertical_slides(
    tmp_path, ambiance
):
    geometry = PlatformService(state_file=None)
    service = (
        make_service(tmp_path)
        if ambiance
        else RegionService(state_file=None, grid_size=5, geometry=geometry)
    )
    service.geometry = geometry
    region = (
        service.add_ambiance(builder(x=-100, y=-100, z=-25))
        if ambiance
        else service.add_region(builder(x=-100, y=-100, z=-25))
    )
    if ambiance:
        region = service.update_ambiance(
            region.id, start_z=-COORDINATE_LIMIT, end_z=COORDINATE_LIMIT
        )
    else:
        region = service.update_properties(
            region.id, {"startZ": -COORDINATE_LIMIT, "endZ": COORDINATE_LIMIT}
        )
    before = service.dump_state()
    with pytest.raises(ValueError):
        if ambiance:
            service.slide_ambiance(region.id, axis="z", delta=1)
        else:
            service.slide_region(region.id, axis="z", delta=1)
    assert service.dump_state() == before


@pytest.mark.parametrize("ambiance", [False, True])
def test_restore_migrates_only_legacy_floor_bounds_and_dumps_canonical(
    tmp_path, ambiance
):
    service = (
        make_service(tmp_path)
        if ambiance
        else RegionService(state_file=None, grid_size=5)
    )
    values = dict(
        id="legacy", name="Old plane", startX=1, startY=1, endX=3, endY=3, floorZ=-25
    )
    if ambiance:
        values["soundId"] = "missing-sound"
    service.restore_state([values])
    [saved] = service.dump_state()
    assert saved["startZ"] == saved["endZ"] == -25
    assert "floorZ" not in saved
    before = service.dump_state()
    with pytest.raises(ValidationError):
        service.restore_state([{**values, "startZ": 1}])
    assert service.dump_state() == before


def test_ambiance_absolute_vertical_edges_and_slide_are_atomic(tmp_path):
    service: AmbianceService = make_service(tmp_path)
    region = service.add_ambiance(builder(z=-5))
    region = service.set_ambiance_edge(region.id, edge="top", coordinate=15)
    moved = service.slide_ambiance_to(region.id, axis="z", coordinate=-10)
    assert (moved.startZ, moved.endZ) == (-10, 10)
    before = service.dump_state()
    with pytest.raises(ValueError):
        service.set_ambiance_edge(region.id, edge="bottom", coordinate=11)
    assert service.dump_state() == before


@pytest.mark.parametrize("ambiance", [False, True])
async def test_authoring_edits_height_slides_once_and_rechecks_stale_or_retired_fields(
    make_world, tmp_path, ambiance
):
    sounds = tmp_path / "sounds"
    sounds.mkdir()
    (sounds / "rain.ogg").write_bytes(b"")
    world = make_world(ambiance_sounds_dir=sounds)
    actor = world.join("Author", x=2, y=2, permissions={"world.structure.edit"})
    service = world.server.ambiance_service if ambiance else world.server.region_service
    region = service.add_ambiance(actor) if ambiance else service.add_region(actor)
    initial_revision = revision(region)

    def current():
        return service.ambiances[region.id] if ambiance else service.regions[region.id]

    async def edit(field, *, value=None, operation=None, expected=None):
        packet = (
            dict(
                type="builder_authoring",
                kind="ambiance",
                action="set",
                targetId=region.id,
                requestId="height",
            )
            if ambiance
            else dict(type="region_update", regionId=region.id)
        )
        packet.update(
            field=field,
            value=value,
            operation=operation,
            expectedRevision=expected or revision(current()),
        )
        await world.server._handle_message(actor, json.dumps(packet))
        result_type = (
            BuilderAuthoringResultPacket if ambiance else RegionActionResultPacket
        )
        return world.transport.last_packet_of_type(actor, result_type)

    assert (await edit("endZ", value=4)).ok
    assert (current().startZ, current().endZ) == (0, 4)
    shifted = await edit("slideZ", operation="previous")
    assert shifted.ok
    if ambiance:
        accepted = next(row for row in shifted.fields if row["id"] == "slideZ")
        assert accepted["value"] == -1 and accepted["displayValue"] == "-1 to 3"
    else:
        assert shifted.message == "-1 to 3"
    assert (current().startZ, current().endZ) == (-1, 3)
    before = current().model_dump()
    assert not (await edit("startZ", value=5)).ok
    assert not (await edit("endZ", value=10, expected=initial_revision)).ok
    assert not (await edit("floorZ", value=100)).ok
    assert current().model_dump() == before
    actor.permissions.clear()
    assert not (await edit("endZ", value=10)).ok
    assert current().model_dump() == before


@pytest.mark.parametrize("ambiance", [False, True])
def test_legacy_restore_normalizes_old_horizontal_corners_only(tmp_path, ambiance):
    service = (
        make_service(tmp_path)
        if ambiance
        else RegionService(state_file=None, grid_size=5)
    )
    old = dict(id="old", name="Legacy", startX=3, startY=4, endX=1, endY=2, floorZ=15)
    if ambiance:
        old["soundId"] = "missing"
    service.restore_state([old])
    [saved] = service.dump_state()
    assert (saved["startX"], saved["startY"], saved["endX"], saved["endY"]) == (
        1,
        2,
        3,
        4,
    )
    assert saved["startZ"] == saved["endZ"] == 15
    with pytest.raises(ValidationError):
        service.restore_state([{**saved, "startX": 4}])
