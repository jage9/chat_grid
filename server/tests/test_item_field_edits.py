"""Exercise authoring through the grid packet handler."""

import json
from pathlib import Path
import pytest

from app.models import ItemActionResultPacket
from app.models import ItemFieldEdit
from app.item_editor import resolve_edit
from app import item_editor
from app.item_catalog import ITEM_TYPE_PROPERTY_METADATA
from app.sound_library import SoundResource
from app.sound_sources import PlaylistEntry


def test_item_inspection_and_editing_share_the_canonical_projection(world, monkeypatch):
    fixture = Path(__file__).parents[2] / "client/src/items/fixtures/item-fields.json"
    projection = json.loads(fixture.read_text())
    item = world.server.item_service.default_item(world.join("owner"), "widget")
    item.title = "Canonical"
    item.endX = item.x + 2
    # Only carryable items add protection rows; this fixture checks field order.
    item.capabilities.remove("carryable")
    monkeypatch.setitem(
        item_editor.ITEM_TYPE_EDITABLE_PROPERTIES, "widget", ("width", "title")
    )
    projected = world.server.item_runtime.outbound_item(item)
    assert projected.editorFields == projection["editorFields"]
    assert projected.inspectFields[:3] == projection["inspectFields"]
    item.params["directional"] = False
    projected = world.server.item_runtime.outbound_item(item)
    assert "facing" not in {row["id"] for row in projected.inspectFields}


def test_decimal_adjustment_can_reach_the_lower_bound(world):
    car = world.server.item_service.default_item(world.join("builder"), "widget")
    car.params.update(emitSound="/sounds/test.ogg", emitSoundSpeed=0.1)
    step = ItemFieldEdit(field="emitSoundSpeed", operation="previous")
    assert resolve_edit(car, step) == 0
    car.params["emitSoundSpeed"] = 0
    with pytest.raises(ValueError, match="End of range"):
        resolve_edit(car, step)


async def test_shared_scalar_metadata_preserves_item_step_and_title_constraints(world):
    actor = world.join("owner")
    grid = world.server
    item = grid.item_service.default_item(actor, "widget")
    grid.item_service.add_item(item)
    metadata = ITEM_TYPE_PROPERTY_METADATA["widget"]
    assert metadata["title"]["minLength"] == 1
    assert metadata["title"]["maxLength"] == 80
    assert metadata["useSound"]["soundPurpose"] == "one-shot"
    assert metadata["emitSound"]["soundPurpose"] == "continuous"

    async def edit(field, value):
        await grid._handle_message(
            actor,
            json.dumps(
                {
                    "type": "item_update",
                    "itemId": item.id,
                    "fieldEdit": {
                        "field": field,
                        "operation": "set",
                        "value": value,
                        "expectedVersion": grid.item_service.items[item.id].version,
                    },
                }
            ),
        )
        return world.transport.last_packet_of_type(actor, ItemActionResultPacket)

    accepted = await edit("width", 2.5)
    assert accepted.ok and accepted.acceptedField["value"] == 3
    previous = grid.item_service.items[item.id].title
    assert not (await edit("title", "")).ok
    assert not (await edit("title", "x" * 81)).ok
    assert grid.item_service.items[item.id].title == previous
    assert (await edit("title", "🎵" * 80)).ok


async def test_remote_field_intents_validate_visibility_versions_and_permissions(world):
    actor = world.join("owner")
    grid = world.server
    item = grid.item_service.default_item(actor, "widget")
    grid.item_service.add_item(item)
    initial_version = item.version
    actor.x += 1

    async def edit(client, **intent):
        await grid._handle_message(
            client,
            json.dumps(
                {
                    "type": "item_update",
                    "itemId": item.id,
                    "fieldEdit": intent,
                    "requestId": "test-field",
                }
            ),
        )
        return world.transport.last_packet_of_type(client, ItemActionResultPacket)

    def fields():
        snapshot = grid.item_runtime.outbound_item(grid.item_service.items[item.id])
        return {row["id"]: row["value"] for row in snapshot.editorFields or []}

    assert fields()["width"] == 1
    assert "emitVolume" not in fields()
    assert not (await edit(actor, field="emitVolume", operation="previous")).ok
    accepted = await edit(actor, field="width", operation="next")
    assert accepted.ok and accepted.acceptedField == {
        "id": "width",
        "value": 2,
        "displayValue": "2",
    }
    assert (await edit(actor, field="width", operation="next")).ok
    assert fields()["width"] == 3
    assert not (
        await edit(
            actor,
            field="title",
            operation="set",
            value="Old",
            expectedVersion=initial_version,
        )
    ).ok
    current = grid.item_service.items[item.id]
    assert (
        await edit(
            actor,
            field="title",
            operation="set",
            value="Current",
            expectedVersion=current.version,
        )
    ).ok
    assert fields()["title"] == "Current"
    guest = world.join("guest", permissions=set())
    assert not (await edit(guest, field="width", operation="next")).ok
    assert fields()["width"] == 3


@pytest.mark.parametrize(
    "patch",
    [
        {"params": {"width": 99}},
        {"title": "Unversioned"},
        {"fieldEdit": {"field": "width", "operation": "next"}, "params": {"width": 99}},
    ],
)
async def test_raw_item_patches_cannot_bypass_projected_fields_or_revisions(
    world, patch
):
    actor = world.join("owner")
    server = world.server
    item = server.item_service.default_item(actor, "widget")
    server.item_service.add_item(item)
    before = item.model_dump()
    await server._handle_message(
        actor,
        json.dumps(
            {
                "type": "item_update",
                "requestId": "raw-rejected",
                "itemId": item.id,
                **patch,
            }
        ),
    )
    rejected = world.transport.last_packet_of_type(actor, ItemActionResultPacket)
    assert rejected.requestId == "raw-rejected" and not rejected.ok
    assert item.model_dump() == before


async def test_a_variable_shown_in_properties_is_edited_like_a_field(world):
    actor = world.join("owner")
    grid = world.server
    item = grid.item_service.default_item(actor, "widget")
    item.params["ruleVariables"] = [
        {"name": "lastWinner", "valueType": "text", "initial": "nobody", "shown": True},
        {"name": "hidden", "valueType": "number", "initial": 0},
    ]
    grid.item_service.add_item(item)

    rows = grid.item_runtime.outbound_item(item).editorFields or []
    shown = next(row for row in rows if row["id"] == "var:lastWinner")
    assert shown["value"] == "nobody"
    assert shown["metadata"]["label"] == "last winner"
    assert shown["metadata"]["valueType"] == "text"
    assert all(row["id"] != "var:hidden" for row in rows)

    await grid._handle_message(
        actor,
        json.dumps(
            {
                "type": "item_update",
                "itemId": item.id,
                "fieldEdit": {
                    "field": "var:lastWinner",
                    "operation": "set",
                    "value": "Ana",
                    "expectedVersion": item.version,
                },
                "requestId": "var",
            }
        ),
    )
    result = world.transport.last_packet_of_type(actor, ItemActionResultPacket)
    assert result.ok and result.acceptedField["displayValue"] == "Ana"
    assert item.ruleState["vars"]["lastWinner"] == "Ana"
    assert item.params["ruleVariables"][0]["initial"] == "Ana"
    inspected = grid.item_runtime.outbound_item(item).inspectFields or []
    assert {"id": "var:lastWinner", "displayValue": "Ana"} in inspected


async def test_use_sound_playlist_mode_is_editable_and_stale_playlist_is_refused(world):
    actor = world.join("owner")
    grid = world.server
    resource = SoundResource(
        id="chimes",
        name="Chimes",
        source="link",
        kind="playlist",
        entries=[
            PlaylistEntry(
                title="First",
                url="https://audio.example/first.ogg",
                kind="recording",
                duration=2,
            ),
            PlaylistEntry(
                title="Live", url="https://audio.example/live", kind="stream"
            ),
        ],
    )
    grid.sound_library.resources[resource.id] = resource
    item = grid.item_service.default_item(actor, "widget")
    item.params["useSound"] = "sound:chimes"
    grid.item_service.add_item(item)
    projection = grid.item_runtime.outbound_item(item)
    assert any(field["id"] == "useSoundSelection" for field in projection.editorFields)

    async def edit(field, value):
        await grid._handle_message(
            actor,
            json.dumps(
                {
                    "type": "item_update",
                    "itemId": item.id,
                    "fieldEdit": {
                        "field": field,
                        "operation": "set",
                        "value": value,
                        "expectedVersion": grid.item_service.items[item.id].version,
                    },
                }
            ),
        )
        return world.transport.last_packet_of_type(actor, ItemActionResultPacket)

    sequential = await edit("useSoundSelection", "sequential")
    accepted = await edit("useSoundSelection", "shuffle")
    assert sequential.ok and accepted.ok
    assert grid.item_service.items[item.id].params["useSoundSelection"] == "shuffle"

    resource.entries = [
        PlaylistEntry(
            title="Unknown duration",
            url="https://audio.example/live.mp3",
            kind="recording",
        )
    ]
    stale_timing = await edit("useSound", "sound:chimes")
    assert not stale_timing.ok and "no available recordings" in stale_timing.message
    assert grid.item_service.items[item.id].params["useSound"] == "sound:chimes"

    resource.entries = [
        PlaylistEntry(title="Live", url="https://audio.example/live", kind="stream")
    ]
    rejected = await edit("useSound", "sound:chimes")
    assert not rejected.ok and "no available recordings" in rejected.message
    assert grid.item_service.items[item.id].params["useSound"] == "sound:chimes"
