"""Named places preserve bounds, permissions and durable state."""

import json
from pathlib import Path

import pytest

from app.builder_authoring import revision
from app.models import RegionActionResultPacket, RegionUpsertPacket
from app.region_service import RegionError, RegionService


def test_index_tracks_each_geometry_mutation_and_bulk_restore(world):
    service = RegionService(state_file=None, grid_size=100)
    builder = world.join("Builder", x=10, y=10)
    region = service.add_region(builder)
    assert [value.id for value in service.at_position(10, 10, 0)] == [region.id]
    service.resize_region(region.id, edge="east", delta=1)
    assert service.at_position(11, 10, 0)
    service.slide_region(region.id, axis="x", delta=1)
    assert not service.at_position(10, 10, 0)
    assert service.at_position(12, 10, 0)
    service.update_properties(region.id, {"startZ": -5, "endZ": -5})
    assert not service.at_position(12, 10, 0)
    assert service.at_position(12, 10, -5)
    service.restore_state(service.dump_state())
    assert service.at_position(12, 10, -5)
    service.remove(region.id)
    assert not service.at_position(12, 10, -5)


def test_regions_overlap_and_survive_restart(world, tmp_path: Path) -> None:
    service = RegionService(state_file=tmp_path / "regions.json", grid_size=5)
    builder = world.join("builder", x=1, y=1, z=15)
    closet = service.add_region(builder)
    studio = service.add_region(builder)
    service.update_region(closet.id, name="Closet")
    service.update_region(studio.id, name="Studio")
    service.resize_region(studio.id, edge="east", delta=1)
    service.resize_region(studio.id, edge="north", delta=1)
    service.save_state()

    loaded = RegionService(state_file=service.state_file, grid_size=5)
    assert loaded.regions == service.regions
    assert loaded.regions[closet.id].startX == 1
    assert loaded.regions[closet.id].startZ == 15
    before = loaded.regions[studio.id]
    with pytest.raises(RegionError, match="positive area"):
        loaded.resize_region(closet.id, edge="west", delta=1)
    with pytest.raises(RegionError):
        loaded.slide_region(studio.id, axis="x", delta=-1)
        loaded.slide_region(studio.id, axis="x", delta=-1)
    # First slide was valid. A rejected second step preserves that state.
    assert loaded.regions[studio.id].endX == before.endX - 1
    with pytest.raises(RegionError):
        loaded.update_region(studio.id, name="  ")


def test_unreadable_regions_are_preserved(tmp_path: Path) -> None:
    path = tmp_path / "regions.json"
    path.write_text('[{"id":"broken"}]')
    service = RegionService(state_file=path, grid_size=5)
    service.save_state()
    assert json.loads(path.read_text()) == []
    assert len(list(tmp_path.glob("regions.json.unreadable-*"))) == 1


@pytest.mark.asyncio
async def test_region_packets_enforce_permission_and_broadcast(world) -> None:
    outsider = world.join("outsider", permissions=set())
    await world.server._handle_message(outsider, json.dumps({"type": "region_add"}))
    assert world.server.region_service.regions == {}
    assert any(
        isinstance(packet, RegionActionResultPacket) and not packet.ok
        for _, packet in world.transport.all_deliveries()
    )
    builder = world.join("builder", z=15)
    await world.server._handle_message(builder, json.dumps({"type": "region_add"}))
    region = next(iter(world.server.region_service.regions.values()))
    assert region.startZ == 15
    assert 15 not in world.server.platform_service.elevations
    assert any(
        isinstance(packet, RegionUpsertPacket)
        for _, packet in world.transport.all_deliveries()
    )
    await world.server._handle_message(
        builder,
        json.dumps(
            dict(
                type="region_update",
                regionId=region.id,
                field="name",
                value="Studio",
                expectedRevision=revision(region),
            )
        ),
    )
    assert world.server.region_service.regions[region.id].name == "Studio"
    renamed = world.server.region_service.regions[region.id]
    await world.server._handle_message(
        builder,
        json.dumps(
            dict(
                type="region_update",
                regionId=region.id,
                field="startZ",
                value=-25,
                expectedRevision=revision(renamed),
            )
        ),
    )
    changed = world.transport.last_packet_of_type(builder, RegionUpsertPacket).region
    assert changed.startZ == -25
    assert changed.editor is not None
    elevation = next(row for row in changed.editor.fields if row["id"] == "startZ")
    assert elevation["value"] == -25
    accepted = world.transport.last_packet_of_type(builder, RegionActionResultPacket)
    assert accepted.ok and accepted.message == "-25"
    await world.server._handle_message(
        builder,
        json.dumps(
            dict(
                type="region_update",
                regionId=region.id,
                field="startZ",
                operation="next",
                expectedRevision=revision(renamed),
            )
        ),
    )
    assert not world.transport.last_packet_of_type(builder, RegionActionResultPacket).ok
    assert world.server.region_service.regions[region.id].startZ == -25
    await world.server._handle_message(
        builder,
        json.dumps(
            dict(
                type="region_delete",
                regionId=region.id,
                expectedRevision=revision(
                    world.server.region_service.regions[region.id]
                ),
            )
        ),
    )
    assert world.server.region_service.regions == {}
