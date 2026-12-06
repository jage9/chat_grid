"""Verify zero-run inclines use the shared authoring and entrance geometry."""

import json

import pytest

from app.incline_authoring import project, set_field
from app.incline_service import InclineError
from app.models import InclineAuthoringResultPacket, Incline


@pytest.mark.parametrize("change,start_z", [(100, 0), (-100, 10)])
async def test_zero_run_authors_a_vertical_segment_and_restores_it(
    world, change, start_z
):
    builder = world.join("Builder")
    await world.server._handle_message(
        builder,
        json.dumps(
            dict(
                type="incline_authoring",
                action="create",
                requestId="ladder",
                draft=dict(
                    name="Ladder",
                    startX=5,
                    startY=5,
                    startZ=start_z,
                    direction="east",
                    length=0,
                    heightChangeTenths=change,
                    travelTimeMs=1000,
                ),
            )
        ),
    )
    reply = world.transport.last_packet_of_type(builder, InclineAuthoringResultPacket)
    assert reply.ok
    service = world.server.incline_service
    ladder = service.inclines[reply.inclineId]
    assert ladder.travelSteps == 1
    assert ladder.xy_at(0) == ladder.xy_at(1) == (5, 5)
    assert (ladder.lowerZ, ladder.upperZ) == (0, 10)
    assert service.unsupported_endpoints(ladder) == [
        ("end" if change > 0 else "start", (5, 5, 10))
    ]
    actor = world.join("Climber", x=5, y=5)
    up = service.climb_plan(actor, "up")
    assert (up.origin, up.target, up.incline.travelTimeMs) == (0, 1, 1000)
    actor.z, actor.incline_id = 10, ladder.id
    assert service.position(actor) == (ladder, 1)
    down = service.climb_plan(actor, "down")
    assert (down.origin, down.target) == (1, 0)
    assert service.nearest_endpoint(actor) == (5, 5, 0)
    with pytest.raises(InclineError, match="no landing"):
        service.climb_plan(actor, "up")
    service.restore_state(service.dump_state())
    assert service.inclines[ladder.id] == ladder
    rows = {row["id"]: row for row in project(ladder, existing=True)}
    assert rows["heightChange"]["label"] == "Height change per step"
    assert rows["travelTimeMs"]["label"] == "Travel time per step (ms)"
    assert rows["endPoint"]["displayValue"] == f"5, 5, {10 if change > 0 else 0}"
    changed = set_field(ladder, "length", None, "next")
    assert changed.length == 2
    assert (
        next(
            row
            for row in project(changed, existing=True)
            if row["id"] == "heightChange"
        )["label"]
        == "Height change per step"
    )


def test_vertical_segment_keeps_whole_height_and_unique_entrance_checks(world):
    service = world.server.incline_service
    values = dict(
        name="Ladder", startX=5, startY=5, startZ=0, direction="east", length=0
    )
    with pytest.raises(InclineError, match="whole elevation"):
        service.add(dict(values, heightChangeTenths=15))
    ladder = service.add(dict(values, heightChangeTenths=100))
    with pytest.raises(InclineError, match="same direction"):
        service.add(dict(values, name="Other ladder", heightChangeTenths=200))
    assert service.entrances_at(5, 5, 0)[0].label == "Ladder, up vertically, face east"
    assert (
        service.entrances_at(5, 5, 10)[0].label == "Ladder, down vertically, face west"
    )
    assert ladder.progress_at(5, 5, 5) is None


@pytest.mark.parametrize(
    "direction,expected",
    [
        ("east", [(0, 0), (5, 0), (10, 0)]),
        ("west", [(0, 0), (-5, 0), (-10, 0)]),
    ],
)
def test_half_square_steps_keep_exact_geometry_and_reverse(direction, expected):
    incline = Incline(
        id="stairs",
        name="Stairs",
        startX=0,
        startY=0,
        startZ=0,
        direction=direction,
        length=2,
        stepLengthTenths=5,
        heightChangeTenths=5,
    )
    assert [incline.horizontal_tenths_at(p) for p in range(3)] == expected
    assert [incline.tenths_at(p) for p in range(3)] == [0, 5, 10]
    descending = incline.model_copy(
        update=dict(
            startX=incline.endX,
            direction="west" if direction == "east" else "east",
            startZ=1,
            heightChangeTenths=-5,
        )
    )
    assert [descending.horizontal_tenths_at(p) for p in range(3)] == expected
    assert [descending.tenths_at(p) for p in range(3)] == [0, 5, 10]


def test_step_length_projected_adjustments_keep_exact_tenths_and_endpoint_preview():
    incline = Incline(
        id="stairs",
        name="Stairs",
        startX=0,
        startY=0,
        startZ=0,
        direction="east",
        length=10,
        heightChangeTenths=10,
    )
    updated = set_field(incline, "stepLength", 0.1)
    assert updated.stepLengthTenths == 1 and updated.endXTenths == 10
    assert (
        next(
            row for row in project(updated, existing=False) if row["id"] == "endPoint"
        )["displayValue"]
        == "1, 0, 10"
    )
    updated = set_field(updated, "stepLength", None, "previous")
    assert updated.stepLengthTenths == 0 and updated.travelSteps == 10
    assert updated.xy_at(5) == (0, 0) and updated.z_at(5) == 5
