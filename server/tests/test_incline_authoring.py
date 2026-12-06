"""Incline authoring projections, revision binding and the shared client fixture."""

import json
from pathlib import Path

import pytest
from pydantic import ValidationError

from app import incline_authoring as authoring
from app.entity_authoring import draft_values
from app.models import InclineAuthoringResultPacket, InclineUpsertPacket

STAIRS = dict(
    name="Stairs", startX=5, startY=10, startZ=0, direction="east",
    length=20, heightChangeTenths=20,
)  # fmt: skip


async def request(world, actor, action, **values):
    world.transport.clear()
    await world.server._handle_message(
        actor,
        json.dumps(
            dict(type="incline_authoring", action=action, requestId="request", **values)
        ),
    )
    return world.transport.last_packet_of_type(actor, InclineAuthoringResultPacket)


def rows(result):
    return {row["id"]: row for row in result.fields}


async def test_new_draft_starts_at_the_builder_and_previews_every_field(world):
    actor = world.join("Builder", x=5, y=5, z=0)
    draft = await request(world, actor, "new")
    assert draft.ok and draft.inclineId is None and draft.revision is None
    assert draft.draft == dict(
        name="Incline",
        startX=5,
        startY=5,
        startZ=0,
        direction="east",
        length=10,
        stepLengthTenths=10,
        heightChangeTenths=10,
        travelTimeMs=200,
        entryEnds="both",
    )
    assert [row["id"] for row in draft.fields] == [
        "name", "startX", "startY", "startZ", "direction", "length", "stepLength", "heightChange",
        "travelTimeMs", "entryEnds", "endPoint", "create",
    ]  # fmt: skip
    assert rows(draft)["endPoint"]["displayValue"] == "15, 5, 10"
    assert not world.server.incline_service.inclines

    for field, value, key, stored in (
        ("name", "  West stairs  ", "name", "West stairs"),
        ("startX", 6, "startX", 6),
        ("startY", 7.0, "startY", 7),
        ("startZ", 1, "startZ", 1),
        ("direction", "north", "direction", "north"),
        ("length", 3, "length", 3),
        ("heightChange", 0.25, "heightChangeTenths", 3),
        ("heightChange", 0.5, "heightChangeTenths", 5),
        ("travelTimeMs", 1000, "travelTimeMs", 1000),
        ("entryEnds", "start", "entryEnds", "start"),
    ):
        draft = await request(
            world, actor, "set", draft=draft.draft, field=field, value=value
        )
        assert draft.ok, (field, draft.message)
        assert draft.draft[key] == stored
    # Unfinished fractional elevations can be saved and reported for later repair.
    assert rows(draft)["heightChange"]["value"] == 0.5
    assert rows(draft)["endPoint"]["displayValue"] == "6, 10, 2.5"
    saved = await request(world, actor, "create", draft=draft.draft)
    assert (saved.ok, saved.message) == (
        True,
        "Endpoint elevation is fractional. See World issues.",
    )


async def test_height_change_steps_in_exact_tenths_skipping_zero(world):
    actor = world.join("Builder")
    draft = (await request(world, actor, "new")).draft | {"heightChangeTenths": 1}
    seen = []
    for operation in ["previous", "previous", "next", "next", "pageDown", "pageUp"]:
        result = await request(
            world, actor, "set", draft=draft, field="heightChange", operation=operation
        )
        assert result.ok, result.message
        draft = result.draft
        seen.append(rows(result)["heightChange"]["value"])
    assert seen == [-0.1, -0.2, -0.1, 0.1, -0.9, 0.1]
    assert draft["heightChangeTenths"] == 1


async def test_stale_height_change_recovers_and_preserves_start_when_accepted(world):
    actor = world.join("Builder", x=0, y=0, z=0)
    service = world.server.incline_service
    positive = STAIRS | dict(startX=0, startY=0, length=10, heightChangeTenths=5)
    for z in (-5, 5):
        service.geometry.mutate(
            None, dict(name=f"Landing {z}", startX=10, endX=10, startY=0, endY=0, z=z)
        )
    opened = await request(world, actor, "create", draft=positive)
    assert opened.ok
    assert rows(opened)["endPoint"]["displayValue"] == "10, 0, 5"

    async def edit(previous, field, value):
        return await request(
            world,
            actor,
            "set",
            inclineId=opened.inclineId,
            expectedRevision=previous.revision,
            field=field,
            value=value,
        )

    retimed = await edit(opened, "travelTimeMs", 300)
    assert retimed.ok and retimed.revision != opened.revision
    stale = await edit(opened, "heightChange", -0.5)
    assert not stale.ok
    assert (
        stale.message
        == "This incline changed. Review its current values and try again."
    )
    assert (stale.draft, stale.fields, stale.revision) == (
        retimed.draft,
        retimed.fields,
        retimed.revision,
    )
    assert rows(stale)["heightChange"]["value"] == 0.5
    accepted = await edit(stale, "heightChange", -0.5)
    assert accepted.ok
    assert accepted.draft == positive | dict(
        heightChangeTenths=-5, travelTimeMs=300, stepLengthTenths=10, entryEnds="both"
    )
    assert rows(accepted)["heightChange"]["value"] == -0.5
    assert rows(accepted)["endPoint"]["displayValue"] == "10, 0, -5"
    service.restore_state(service.dump_state())
    persisted = await request(world, actor, "inspect", inclineId=opened.inclineId)
    assert (persisted.draft, persisted.fields) == (accepted.draft, accepted.fields)


async def test_incline_travel_time_is_versioned_and_survives_dataset_reload(world):
    actor = world.join("Builder", x=5, y=10)
    created = await request(world, actor, "create", draft=STAIRS)
    assert created.draft["travelTimeMs"] == 200
    edited = await request(
        world,
        actor,
        "set",
        inclineId=created.inclineId,
        expectedRevision=created.revision,
        field="travelTimeMs",
        value=1000,
    )
    assert edited.ok and edited.draft["travelTimeMs"] == 1000
    stale = await request(
        world,
        actor,
        "set",
        inclineId=created.inclineId,
        expectedRevision=created.revision,
        field="travelTimeMs",
        value=100,
    )
    assert not stale.ok and stale.draft["travelTimeMs"] == 1000
    service = world.server.incline_service
    service.restore_state(service.dump_state())
    assert service.inclines[created.inclineId].travelTimeMs == 1000


async def test_entry_ends_choice_is_revision_bound_and_survives_reload(world):
    actor = world.join("Builder", x=5, y=10)
    opened = await request(world, actor, "create", draft=STAIRS)
    field = rows(opened)["entryEnds"]
    assert field["value"] == "both"
    assert [option["id"] for option in field["options"]] == [
        "both",
        "start",
        "end",
        "none",
    ]
    assert all(option["tooltip"] for option in field["options"])
    changed = await request(
        world,
        actor,
        "set",
        inclineId=opened.inclineId,
        expectedRevision=opened.revision,
        field="entryEnds",
        value="start",
    )
    assert changed.ok and changed.draft["entryEnds"] == "start"
    stale = await request(
        world,
        actor,
        "set",
        inclineId=opened.inclineId,
        expectedRevision=opened.revision,
        field="entryEnds",
        value="none",
    )
    assert not stale.ok and rows(stale)["entryEnds"]["value"] == "start"
    accepted = await request(
        world,
        actor,
        "set",
        inclineId=opened.inclineId,
        expectedRevision=stale.revision,
        field="entryEnds",
        value="none",
    )
    assert accepted.ok and accepted.draft["entryEnds"] == "none"
    service = world.server.incline_service
    service.restore_state(service.dump_state())
    assert service.inclines[opened.inclineId].entryEnds == "none"


def test_restore_rejects_unannouncable_incline_names(world):
    service = world.server.incline_service
    saved = {**STAIRS, "id": "stairs", "name": "  West stairs  "}
    service.restore_state([saved])
    with pytest.raises(ValidationError):
        service.restore_state([{**saved, "name": "   "}])
    assert service.inclines["stairs"].name == "West stairs"


@pytest.mark.parametrize(
    "field, change, message",
    [
        ("heightChange", dict(value=0), "Height change per step cannot be zero."),
        ("heightChange", dict(value=-0.01), "Height change per step cannot be zero."),
        (
            "heightChange",
            dict(value=100.1),
            "Keep height change per step from -100 to 100.",
        ),
        ("heightChange", dict(value="1"), "Enter a number for this property."),
        ("heightChange", dict(value=True), "Enter a number for this property."),
        ("heightChange", dict(operation="next"), "End of range."),
        ("length", dict(value=2.5), "Enter a whole number."),
        (
            "travelTimeMs",
            dict(value=99),
            "Keep travel time per step (ms) from 100 to 1000.",
        ),
        (
            "travelTimeMs",
            dict(value=1001),
            "Keep travel time per step (ms) from 100 to 1000.",
        ),
        ("travelTimeMs", dict(value=200.5), "Enter a whole number."),
        (
            "endPoint",
            dict(value="1, 2, 3"),
            "End point is calculated and cannot be set.",
        ),
        ("heightChangeTenths", dict(value=1), "Unknown incline property."),
        ("entryEnds", dict(value="lower"), "Choose which ends allow entry."),
        ("id", dict(value=1), "Unknown incline property."),
        ("create", dict(value=1), "Unknown incline property."),
    ],
)
async def test_invalid_draft_edits_are_rejected_unchanged(
    world, field, change, message
):
    actor = world.join("Builder")
    draft = (await request(world, actor, "new")).draft | {"heightChangeTenths": 1000}
    rejected = await request(world, actor, "set", draft=draft, field=field, **change)
    assert (rejected.ok, rejected.message, rejected.draft) == (False, message, draft)


async def test_live_edits_are_revision_bound_and_broadcast(world):
    actor = world.join("Builder", x=5, y=10)
    created = await request(world, actor, "create", draft=STAIRS)
    assert created.ok and created.inclineId and created.revision
    assert rows(created)["delete"]["confirmation"] == "Delete Stairs?"
    upsert = world.transport.last_packet_of_type(actor, InclineUpsertPacket)
    assert upsert.incline.listEntry == {
        "id": created.inclineId,
        "label": "Stairs, 5, 10 to 25, 10, elevation 0 to 40",
        "tooltip": "Edit the climbing route, step timing and allowed entry ends.",
    }

    async def edit(expected, field, **change):
        return await request(
            world,
            actor,
            "set",
            inclineId=created.inclineId,
            expectedRevision=expected,
            field=field,
            **change,
        )

    slid = await edit(created.revision, "startY", operation="next")
    assert slid.ok and slid.draft["startY"] == 11 and slid.revision != created.revision
    stale = await edit(created.revision, "name", value="Late")
    assert (stale.ok, stale.message) == (
        False,
        "This incline changed. Review its current values and try again.",
    )
    assert (stale.draft, stale.revision) == (slid.draft, slid.revision)
    shifted = await edit(slid.revision, "startZ", value=1)
    assert shifted.ok and shifted.draft["startZ"] == 1
    service = world.server.incline_service
    incline = service.inclines[created.inclineId]
    assert service.unsupported_endpoints(incline) == [
        ("start", (5, 11, 1)),
        ("end", (25, 11, 41)),
    ]
    inspected = await request(world, actor, "inspect", inclineId=created.inclineId)
    assert (inspected.draft, inspected.revision) == (shifted.draft, shifted.revision)


async def test_permission_is_required_and_denials_leak_no_projection(world):
    outsider = world.join("Outsider", permissions=set())
    denied = await request(world, outsider, "new")
    assert (denied.ok, denied.message, denied.fields) == (
        False,
        "Not authorized to edit world inclines.",
        None,
    )
    missing = await request(world, world.join("Builder"), "inspect", inclineId="x")
    assert (missing.ok, missing.message, missing.draft) == (
        False,
        "Incline not found.",
        None,
    )


def test_client_projection_fixture_tracks_server_contract():
    path = (
        Path(__file__).resolve().parents[2]
        / "client/src/input/inclineAuthoring.fixture.json"
    )
    fixture = json.loads(path.read_text(encoding="utf-8-sig"))
    projected = authoring.candidate(
        STAIRS | dict(startX=0, startY=0, length=10, heightChangeTenths=5)
    )
    assert fixture == dict(
        draft=draft_values(projected),
        fields=authoring.project(projected, existing=True),
    )
    upper = next(row for row in fixture["fields"] if row["id"] == "endPoint")
    assert upper["displayValue"] == "10, 0, 5"
