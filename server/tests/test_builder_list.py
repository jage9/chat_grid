"""Canonical ordering for World Builder entity lists."""

import json
from pathlib import Path

from app.ambiance_service import AmbianceService
from app.builder_list import with_list_entry
from app.models import (
    AmbianceRegion,
    NamedRegion,
    Platform,
    Travelator,
    WallStructure,
    WallDoor,
)
from app.builder_authoring import revision
from app.platform_service import PlatformService
from app.region_service import RegionService
from app.structure_service import StructureService
from app.travelator_service import TravelatorService


def test_shared_builder_descriptions_and_door_edges():
    examples = json.loads(
        (
            Path(__file__).parents[2]
            / "client/src/input/builderPresentation.fixture.json"
        ).read_text()
    )
    kinds = {
        "platform": Platform,
        "region": NamedRegion,
        "wall": WallStructure,
        "ambiance": AmbianceRegion,
        "travelator": Travelator,
    }
    for example in examples:
        entity = kinds[example["kind"]].model_validate(example["entity"])
        projected = with_list_entry(entity)
        assert projected.listEntry == example["listEntry"]
        assert entity.listEntry is None
        assert revision(projected) == revision(entity)
        if isinstance(projected, WallStructure):
            assert projected.doors[0].listEntry == example["doorEntry"]
            assert entity.doors[0].listEntry is None


def test_list_entries_are_transient_in_service_dumps(tmp_path) -> None:
    platform = Platform(
        id="platform", name="Floor", startX=0, startY=0, endX=4, endY=4, z=0
    )
    region = NamedRegion(
        id="region", name="Hall", startZ=0, endZ=0, startX=0, startY=0, endX=0, endY=0
    )
    wall = WallStructure(
        id="wall",
        startZ=0,
        endZ=0,
        startX=0,
        startY=0,
        orientation="horizontal",
        length=1,
        doors=[WallDoor(id="door", offset=0, z=0)],
    )
    ambiance = AmbianceRegion(
        id="ambiance",
        name="Rain",
        soundId="rain",
        startZ=0,
        endZ=0,
        startX=0,
        startY=0,
        endX=0,
        endY=0,
    )
    travelator = Travelator(
        id="belt", name="Belt", floorZ=0, startX=0, startY=0, endX=1, endY=0
    )

    platforms = PlatformService(state_file=None, grid_size=5)
    platforms.platforms = {platform.id: with_list_entry(platform)}
    regions = RegionService(state_file=None, grid_size=5)
    regions.regions = {region.id: with_list_entry(region)}
    structures = StructureService(state_file=None, grid_size=5, presets={})
    structures.structures = {wall.id: with_list_entry(wall)}
    ambiances = AmbianceService(
        state_file=None, grid_size=5, sounds_dir=tmp_path / "sounds"
    )
    ambiances.ambiances = {ambiance.id: with_list_entry(ambiance)}
    travelators = TravelatorService(state_file=None, geometry=platforms)
    travelators.travelators = {travelator.id: with_list_entry(travelator)}

    assert with_list_entry(platform).listEntry is not None
    assert with_list_entry(region).listEntry is not None
    assert with_list_entry(wall).listEntry is not None
    assert with_list_entry(ambiance).listEntry is not None
    assert with_list_entry(travelator).listEntry is not None
    assert platform.listEntry is None
    assert region.listEntry is None
    assert wall.listEntry is None
    assert ambiance.listEntry is None
    assert travelator.listEntry is None
    durable = [
        platforms.dump_state(),
        regions.dump_state(),
        structures.dump_state(),
        ambiances.dump_state(),
        travelators.dump_state(),
    ]
    assert all("listEntry" not in entry for dataset in durable for entry in dataset)
    assert "listEntry" not in structures.dump_state()[0]["doors"][0]
