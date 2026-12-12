"""Exercise the same geometry for browser-independent sound listeners."""

import itertools
import json
from dataclasses import replace
from pathlib import Path

import pytest

from app.acoustics import AcousticEvaluator, AcousticMix, AcousticPoint, EnclosurePlan
from app.elevator_service import vertical_stops
from app.models import ElevatorAcousticPhase, WallDoor, WallStructure
from app.protocol_models.spaces import Elevator, ElevatorLive
from app.structure_service import StructureService
from app.world_audio_sources import WorldAudioCatalog, elevator_sources


def car_sources(car):
    elevator, live = car
    return elevator_sources(
        elevator, live, (elevator.landing.x, elevator.landing.y, elevator.landing.z)
    )


def evaluator_for(walls, cars, elevator_phase=None):
    """Install test walls in the same canonical edge index used by the grid."""
    structures = StructureService(state_file=None, grid_size=100, presets={})
    for wall in walls:
        structures._insert(wall)
    enclosures = {}
    for car in cars.values():
        for source in car_sources(car):
            if source.zone_id is not None and source.enclosure is not None:
                phase = elevator_phase(car) if elevator_phase else None
                enclosures[source.zone_id] = source.enclosure.sample(
                    source.zone_id, phase
                )
    return AcousticEvaluator(structures, enclosures)


def test_browser_wall_interpolation_fixture_matches_authoritative_paths():
    cases = json.loads(
        (
            Path(__file__).parents[2] / "client/src/state/fixtures/acousticPaths.json"
        ).read_text()
    )
    for case in cases:
        evaluator = evaluator_for(
            [WallStructure.model_validate(row) for row in case["structures"]], {}
        )
        listener = AcousticPoint(
            **case["listener"], acoustic_zone_id=f"floor:{case['listener']['z']}"
        )
        source = AcousticPoint(
            **case["source"], acoustic_zone_id=f"floor:{case['source']['z']}"
        )
        mix = evaluator.evaluate(listener, source)
        assert {"gain": mix.gain, "lowpassHz": mix.lowpass_hz} == case["expected"], (
            case["name"]
        )


def point(x, y, z=0, zone=None):
    return AcousticPoint(x, y, z, zone or f"floor:{z}")


def wall(**values):
    return WallStructure.model_validate(
        dict(
            id="wall",
            startZ=0,
            endZ=0,
            startX=1,
            startY=0,
            orientation="vertical",
            length=3,
        )
        | values
    )


@pytest.mark.parametrize("transmission,cutoff", [(0, 800), (0.5, 2200), (1, 20_000)])
def test_wall_material_applies_to_any_listener_and_source(transmission, cutoff):
    evaluator = evaluator_for(
        [wall(soundTransmission=transmission, occlusionLowpassHz=cutoff)], {}
    )
    a, b = point(0, 1), point(2, 1)
    assert evaluator.evaluate(a, b) == AcousticMix(transmission, cutoff)
    assert evaluator.can_transmit(a, b) == (transmission > 0)
    assert evaluator.evaluate(b, a) == evaluator.evaluate(a, b)


def test_two_curtains_multiply_and_a_fully_blocking_edge_stops_the_path():
    walls = [
        wall(soundTransmission=0.5, occlusionLowpassHz=2200),
        wall(id="second", startX=3, soundTransmission=0.25, occlusionLowpassHz=4000),
    ]
    a, b = point(0, 1), point(4, 1)
    assert evaluator_for(walls, {}).evaluate(a, b) == AcousticMix(0.125, 2200)
    walls[1].soundTransmission = 0
    assert not evaluator_for(walls, {}).can_transmit(a, b)


def test_empty_wall_index_skips_tracing_but_tracks_live_walls_and_enclosures(
    make_world, monkeypatch
):
    world = make_world(
        structure_presets={
            "curtain": {"soundTransmission": 0.5, "occlusionLowpassHz": 2200}
        }
    )
    actor = world.join("Builder", x=2, y=2)
    structures = world.server.structure_service
    zone = "cabin:test"
    evaluator = AcousticEvaluator(structures, {zone: EnclosurePlan(zone, 0.25, 800, 1)})
    listener, floor, cabin = point(2, 2), point(4, 2), point(4, 2, zone=zone)

    def empty_index():
        def unexpected_edge(*args):
            pytest.fail("An empty wall index must not perform a ray edge lookup")

        with monkeypatch.context() as patch:
            patch.setattr(structures, "acoustic_wall_at", unexpected_edge)
            assert evaluator.evaluate(listener, floor) == AcousticMix()
            assert evaluator.evaluate(listener, cabin) == AcousticMix(0.25, 800)
            assert evaluator.hearing_plan(listener, cabin, 2) is not None
            assert evaluator.hearing_plan(listener, cabin, 1) is None
            assert (
                evaluator.hearing_plan(listener, point(4, 2, zone="cabin:missing"), 2)
                is None
            )

    empty_index()
    wall = structures.add_wall(actor, preset_id="curtain", direction="east")
    assert evaluator.evaluate(listener, floor) == AcousticMix(0.5, 2200)
    assert evaluator.evaluate(listener, cabin) == AcousticMix(0.125, 800)
    structures.remove(wall.id)
    empty_index()


def test_door_inherits_wall_material_and_opening_removes_its_edge():
    barrier = wall(doors=[WallDoor(id="door", title="Door", offset=1, z=0)])
    a, b = point(0, 1), point(2, 1)
    assert evaluator_for([barrier], {}).evaluate(a, b).gain == 0
    barrier.soundTransmission = 0.6
    assert evaluator_for([barrier], {}).evaluate(a, b).gain == 0.6
    barrier.doors[0].isOpen = True
    assert evaluator_for([barrier], {}).evaluate(a, b) == AcousticMix()
    assert evaluator_for([barrier], {}).evaluate(point(0, 2), point(2, 2)).gain == 0.6


def test_open_door_is_absent_from_corner_grazing_in_canonical_index():
    structures = StructureService(state_file=None, grid_size=20, presets={})
    doorway = wall(
        id="doorway",
        length=1,
        doors=[WallDoor(id="door", title="Door", offset=0, z=0, isOpen=True)],
    )
    curtain = wall(
        id="curtain",
        orientation="horizontal",
        startX=0,
        startY=1,
        length=1,
        soundTransmission=0.5,
        occlusionLowpassHz=800,
    )
    structures._insert(doorway)
    structures._insert(curtain)
    assert structures.acoustic_wall_at(0, "vertical", 1, 0) is None
    result = AcousticEvaluator(structures, {}).evaluate(point(0, 0), point(1, 1))
    assert result == AcousticMix(0.75, 4000)


def test_endpoint_graze_and_closed_corner_are_distinct():
    north = wall(id="north", startX=4, startY=5, orientation="horizontal", length=1)
    east = wall(id="east", startX=5, startY=4, length=1)
    a, b = point(4, 4), point(5, 5)
    assert evaluator_for([north], {}).evaluate(a, b) == AcousticMix(0.5, 4000)
    assert not evaluator_for([north, east], {}).can_transmit(a, b)
    north.length = 2
    assert not evaluator_for([north], {}).can_transmit(a, b)


def test_all_corner_combinations_are_reciprocal():
    edges = [
        wall(
            id="west",
            startX=4,
            startY=5,
            orientation="horizontal",
            length=1,
            soundTransmission=0.2,
        ),
        wall(
            id="east",
            startX=5,
            startY=5,
            orientation="horizontal",
            length=1,
            soundTransmission=0.4,
        ),
        wall(id="south", startX=5, startY=4, length=1, soundTransmission=0.6),
        wall(id="north", startX=5, startY=5, length=1, soundTransmission=0.8),
    ]
    for mask in itertools.product([False, True], repeat=4):
        evaluator = evaluator_for(
            [edge for edge, include in zip(edges, mask) if include], {}
        )
        for a, b in [(point(4, 4), point(5, 5)), (point(4, 5), point(5, 4))]:
            assert evaluator.evaluate(a, b) == evaluator.evaluate(b, a)


def test_cross_elevation_retains_existing_open_air_behavior():
    evaluator = evaluator_for([wall()], {})
    assert evaluator.evaluate(point(0, 1), point(2, 1, 1)) == AcousticMix()
    assert evaluator.evaluate(point(0, 1), point(2, 1, 1, "floor:900")) == AcousticMix()


def elevator(state="moving", identity="car"):
    stops = vertical_stops(1, 1, (0, 40))
    car = Elevator(id=identity, stops=stops, landingStopId=stops[0].id)
    return car, ElevatorLive(state=state)


def test_cabins_leak_sound_at_all_elevations_and_same_cabin_is_open_air():
    item = elevator()
    evaluator = evaluator_for([], {"car": item})
    cabin = point(0, 0, 10, "elevator:car")
    assert evaluator.evaluate(cabin, point(0, 0)) == AcousticMix(0.25, 800)
    assert evaluator.evaluate(cabin, cabin) == AcousticMix()
    assert not evaluator.can_transmit(cabin, point(0, 0, 10, "elevator:missing"))
    other = elevator(identity="other")
    evaluator = evaluator_for([], {"car": item, "other": other})
    assert evaluator.evaluate(cabin, point(0, 0, 10, "elevator:other")).gain == 0.0625


def test_catalog_rejects_two_owners_of_one_enclosure_without_replacing_either():
    catalog = WorldAudioCatalog()
    (first,) = car_sources(elevator())
    (second,) = car_sources(elevator(identity="other"))
    catalog.replace("first", (first,))
    catalog.replace("second", (second,))

    with pytest.raises(ValueError, match="already owns zone"):
        catalog.replace("second", (replace(second, zone_id=first.zone_id),))
    with pytest.raises(ValueError, match="already owns anchor"):
        catalog.replace("second", (replace(second, id=first.id),))

    assert catalog.enclosures == {first.zone_id: first, second.zone_id: second}
    assert catalog.sources == {first.id: first, second.id: second}


@pytest.mark.parametrize(
    "state,elapsed,gain",
    [
        ("opening", 0, 0.25),
        ("opening", 500, 0.625),
        ("arriving", 1000, 1),
        ("closing", 0, 1),
        ("closing", 500, 0.625),
        ("closing", 1000, 0.25),
    ],
)
def test_door_timeline_samples_authoritative_phase(state, elapsed, gain):
    item = elevator(state)
    phase = ElevatorAcousticPhase(id=1, state=state, elapsedMs=elapsed, durationMs=1000)
    evaluator = evaluator_for([], {"car": item}, lambda _item: phase)
    mix = evaluator.evaluate(point(0, 0, zone="elevator:car"), point(0, 0))
    assert mix.gain == gain
    assert 800 <= mix.lowpass_hz <= 20_000
    plan = evaluator.plan(point(0, 0, zone="elevator:car"), point(0, 0))
    assert plan.walls == AcousticMix()
    assert len(plan.barriers) == 1
    assert plan.barriers[0].phase == phase
    assert plan.barriers[0].strength == pytest.approx((1 - gain) / 0.75)


@pytest.mark.parametrize(
    "case",
    json.loads(
        (
            Path(__file__).parents[2]
            / "client/src/state/fixtures/retiredBrowserAcousticPaths.json"
        ).read_text()
    ),
    ids=lambda case: case["name"],
)
def test_all_retired_browser_wall_cases_run_through_authoritative_evaluator(case):
    """The retired tracer's 92 distinct cases remain checks of the production grid path."""
    evaluator = evaluator_for(
        [WallStructure.model_validate(row) for row in case["structures"]], {}
    )
    actual = evaluator.evaluate(
        AcousticPoint(
            **case["listener"], acoustic_zone_id=f"floor:{case['listener']['z']}"
        ),
        AcousticPoint(
            **case["source"], acoustic_zone_id=f"floor:{case['source']['z']}"
        ),
    )
    assert actual.gain == pytest.approx(case["expected"]["gain"])
    assert actual.lowpass_hz == pytest.approx(case["expected"]["lowpassHz"])


def test_retired_browser_edge_membership_case_uses_canonical_wall_edges():
    run = WallStructure(
        id="run",
        startZ=0,
        endZ=0,
        startX=2,
        startY=3,
        orientation="horizontal",
        length=3,
    )
    edges = set(StructureService.wall_edges(run))
    assert ("horizontal", 2, 3) in edges
    assert ("horizontal", 4, 3) in edges
    assert ("horizontal", 5, 3) not in edges


@pytest.mark.parametrize(
    "state,elapsed,duration,expected",
    [
        ("opening", 0, 2600, 0.25),
        ("opening", 1300, 2600, 0.625),
        ("closing", 0, 3700, 1),
        ("closing", 4000, 3700, 0.25),
        ("arriving", 1500, 3000, 0.625),
        ("arriving", 2000, 3000, 0.75),
        ("arriving", 2250, 3000, 0.8125),
        ("arriving", 3000, 3000, 1),
    ],
)
def test_retired_browser_join_and_phase_cases_use_authoritative_timeline(
    state, elapsed, duration, expected
):
    item = elevator(state)
    phase = ElevatorAcousticPhase(
        id=10, state=state, elapsedMs=elapsed, durationMs=duration
    )
    evaluator = evaluator_for([], {"car": item}, lambda _item: phase)
    assert evaluator.evaluate(
        point(0, 0, zone="elevator:car"), point(0, 0)
    ).gain == pytest.approx(expected)
