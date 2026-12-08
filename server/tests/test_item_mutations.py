"""Authoring revisions reject lost updates while volatile progress stays editable."""

from copy import deepcopy
from dataclasses import replace
import json
from pathlib import Path

import pytest

from app.item_presets import apply_preset
from app.item_mutations import AuthoredSnapshot, commit_item_mutation
from app.item_type_handlers import ITEM_TYPE_HANDLERS
from app.item_types import ItemUseResult
from app.models import ItemActionResultPacket


def test_snapshot_copies_complete_effect_chains_before_in_place_mutation(world):
    item = world.server.item_service.default_item(world.join("Builder"), "widget")
    item.params.update(
        emitSound="/sounds/tone.ogg", emitEffects=[{"effect": "reverb", "value": 30}]
    )
    before = AuthoredSnapshot.capture(item)
    initial = item.version
    item.params["emitEffects"][0]["value"] = 75
    commit_item_mutation(item, before, now_ms=5, actor=("owner", "Owner"))
    assert item.version == initial + 1
    assert before._values["emitEffects"] == [{"effect": "reverb", "value": 30}]


def test_snapshot_uses_visibility_union_but_ignores_fields_hidden_in_both_states(world):
    item = world.server.item_service.default_item(world.join("Builder"), "widget")
    before = AuthoredSnapshot.capture(item)
    initial = item.version
    item.params["emitEffects"] = [{"effect": "reverb", "value": 30}]
    commit_item_mutation(item, before, now_ms=5, actor=("owner", "Owner"))
    assert item.version == initial
    item.params["emitSound"] = "/sounds/tone.ogg"
    before = AuthoredSnapshot.capture(item)
    item.params["emitEffects"][0]["value"] = 75
    item.params["emitSound"] = ""
    commit_item_mutation(item, before, now_ms=6, actor=("owner", "Owner"))
    assert item.version == initial + 1


async def test_native_use_snapshots_nested_authored_values_before_plugin_runs(
    world, monkeypatch
):
    server = world.server
    actor = world.join("Builder")
    item = server.item_service.default_item(actor, "widget")
    item.params.update(
        emitSound="/sounds/tone.ogg", emitEffects=[{"effect": "reverb", "value": 30}]
    )
    server.item_service.add_item(item)
    original = item.version

    def change_effect(used_item, nickname):
        used_item.params["emitEffects"][0]["value"] = 75
        return ItemUseResult("Changed effect.", "", updated_params=used_item.params)

    monkeypatch.setitem(
        ITEM_TYPE_HANDLERS,
        "widget",
        replace(ITEM_TYPE_HANDLERS["widget"], use=change_effect),
    )
    await server._handle_message(
        actor, json.dumps(dict(type="item_use", itemId=item.id))
    )
    assert world.transport.last_packet_of_type(actor, ItemActionResultPacket).ok
    assert item.version == original + 1
    assert item.params["emitEffects"] == [{"effect": "reverb", "value": 75}]


@pytest.mark.parametrize("kind", ["widget", "radio_station"])
async def test_accepted_switch_action_invalidates_an_older_property_set(world, kind):
    server = world.server
    actor = world.join("Builder")
    item = server.item_service.default_item(actor, kind)
    if kind == "widget":
        apply_preset(item, "switch")  # a widget switches through this preset's rule
    server.item_service.add_item(item)
    original = item.version
    await server._handle_message(
        actor, json.dumps(dict(type="item_use", itemId=item.id))
    )
    # A widget switches through its starting rule, after the use itself.
    await server.item_runtime.rules.settle()
    assert item.params["enabled"] is False and item.version == original + 1
    await server._handle_message(
        actor,
        json.dumps(
            dict(
                type="item_update",
                itemId=item.id,
                requestId="stale",
                fieldEdit=dict(
                    field="enabled",
                    operation="set",
                    value=True,
                    expectedVersion=original,
                ),
            )
        ),
    )
    denied = world.transport.last_packet_of_type(actor, ItemActionResultPacket)
    assert not denied.ok and "changed" in denied.message
    assert item.params["enabled"] is False and item.version == original + 1


async def test_radio_metadata_does_not_invalidate_an_existing_editor_draft(world):
    server = world.server
    actor = world.join("Builder")
    item = server.item_service.default_item(actor, "radio_station")
    server.item_service.add_item(item)
    original = item.version
    runtime = server.item_runtime.runtimes["radio_station"]
    await runtime.apply_metadata([(item, None)], ("Station", "Track"), "")
    assert item.params["nowPlaying"] == "Track" and item.version == original
    await server._handle_message(
        actor,
        json.dumps(
            dict(
                type="item_update",
                itemId=item.id,
                fieldEdit=dict(
                    field="title",
                    operation="set",
                    value="My radio",
                    expectedVersion=original,
                ),
            )
        ),
    )
    assert world.transport.last_packet_of_type(actor, ItemActionResultPacket).ok
    assert item.title == "My radio" and item.version == original + 1


async def test_cabin_motion_preserves_authoring_revision_and_current_editor(world):
    server = world.server
    actor = world.join("Builder")
    car = server.item_service.default_item(actor, "elevator")
    server.item_service.add_item(car)
    original = car.version
    runtime = server.item_runtime.runtimes["elevator"]
    car.params.update(state="moving", targetZ=40, currentZ=10)
    runtime._touch(car)
    car.params.update(state="door_open", currentZ=40, targetZ=None)
    runtime._touch(car)
    assert car.version == original
    await server._handle_message(
        actor,
        json.dumps(
            dict(
                type="item_update",
                itemId=car.id,
                fieldEdit=dict(
                    field="speed", operation="set", value=12.5, expectedVersion=original
                ),
            )
        ),
    )
    assert world.transport.last_packet_of_type(actor, ItemActionResultPacket).ok
    assert car.params["speed"] == 12.5 and car.version == original + 1


async def switch_editor_case(world):
    """Produce the same action/edit transcript consumed by normal browser controls."""
    server = world.server
    actor = world.join("Builder", client_id="builder")
    item = server.item_service.default_item(actor, "widget")
    apply_preset(item, "switch")  # a widget switches through this preset's rule
    item.id, item.title, item.createdAt, item.updatedAt = (
        "switch-item",
        "Workshop source",
        1,
        1,
    )
    server.item_service.add_item(item)
    raw_definition = next(
        entry
        for entry in server._build_ui_definitions()["itemTypes"]
        if entry["type"] == "widget"
    )
    metadata_keys = (
        "valueType",
        "label",
        "tooltip",
        "range",
        "maxLength",
        "visibleWhen",
    )
    definition = {
        "type": "widget",
        "editableProperties": raw_definition["editableProperties"],
        "propertyMetadata": {
            key: {
                name: value
                for name, value in raw_definition["propertyMetadata"][key].items()
                if name in metadata_keys
            }
            for key in ("title", "enabled")
        },
    }

    def snapshot():
        projected = server.item_runtime.outbound_item(item)
        return {
            "title": item.title,
            "version": item.version,
            "params": deepcopy(item.params),
            "editorFields": projected.editorFields,
        }

    initial = snapshot()
    use = dict(type="item_use", itemId=item.id)
    await server._handle_message(actor, json.dumps(use))
    await server.item_runtime.rules.settle()
    after_action = snapshot()
    draft = dict(
        field="title",
        operation="set",
        value="Keep my draft",
        expectedVersion=initial["version"],
    )
    await server._handle_message(
        actor,
        json.dumps(
            dict(
                type="item_update",
                itemId=item.id,
                requestId="stale-editor",
                fieldEdit=draft,
            )
        ),
    )
    denied = world.transport.last_packet_of_type(
        actor, ItemActionResultPacket
    ).model_dump(exclude_none=True)
    denied.pop("requestId")
    retry = {**draft, "expectedVersion": item.version}
    await server._handle_message(
        actor,
        json.dumps(
            dict(
                type="item_update",
                itemId=item.id,
                requestId="fresh-editor",
                fieldEdit=retry,
            )
        ),
    )
    accepted = world.transport.last_packet_of_type(
        actor, ItemActionResultPacket
    ).model_dump(exclude_none=True)
    accepted.pop("requestId")
    return dict(
        itemId=item.id,
        definition=definition,
        initial=initial,
        use=use,
        afterAction=after_action,
        draft=draft,
        denied=denied,
        retry=retry,
        accepted=accepted,
        afterRetry=snapshot(),
    )


async def test_composed_switch_editor_transcript_matches_browser_fixture(world):
    expected = json.loads(
        (
            Path(__file__).parents[2] / "client/src/items/fixtures/composed-switch.json"
        ).read_text()
    )
    actual = await switch_editor_case(world)
    assert actual == expected
    assert not actual["denied"]["ok"] and actual["accepted"]["ok"]
    assert actual["afterRetry"]["params"]["enabled"] is False
