"""Checkpoint capture and restore through the live packet entry point."""

from __future__ import annotations

from app.item_rules.model import set_shown_variable

from .conftest import make_teleporter

import asyncio
import json
from pathlib import Path

import pytest

from app.protocol_models.items import ItemActionResultPacket
from app.protocol_models.player import BroadcastPositionPacket, TeleportTransitionPacket
from app.items.types.piano.songs import PIANO_SONGS
from app.models import CheckpointResultPacket, WorldRestoredPacket
from app.checkpoint_ui import checkpoint_ui

from .conftest import World


def test_shared_checkpoint_catalog_owns_order_choices_and_label_constraints():
    cases = json.loads(
        (
            Path(__file__).parents[2] / "client/src/input/checkpointUi.fixture.json"
        ).read_text()
    )
    for name, grants in [
        ("all", {"capture", "view", "restore"}),
        ("viewOnly", {"view"}),
        ("captureOnly", {"capture"}),
        ("none", set()),
    ]:
        assert (
            checkpoint_ui({f"world.checkpoint.{grant}" for grant in grants})
            == cases[name]
        )
    all_actions = checkpoint_ui(
        {
            "world.checkpoint.capture",
            "world.checkpoint.view",
            "world.checkpoint.restore",
        }
    )["pages"]
    assert all_actions["home"][0]["executor"]["action"] == {
        "id": "capture",
        "data": {},
    }
    final_page = checkpoint_ui({"world.checkpoint.view"}, page=2, has_next=False)[
        "pages"
    ]["list"]
    assert [row["id"] for row in final_page] == ["previous", "empty"]


async def test_restore_rechecks_permission_after_preview_and_returns_current_choices(
    make_world, tmp_path
):
    world = make_world(state_file=tmp_path / "items.json")
    actor = world.join("Builder")
    saved = await request(world, actor, "capture", label="Safe point")
    assert saved.ok and saved.checkpoints
    checkpoint = saved.checkpoints[0]
    assert checkpoint.displayLabel.startswith("Safe point")
    preview = await request(world, actor, "preview", checkpointId=checkpoint.id)
    assert preview.ok and preview.preview
    assert preview.preview.confirmationPrompt.startswith(
        "Restore Safe point for everyone?"
    )
    assert preview.preview.restoreAction is not None
    assert preview.preview.restoreAction.executor.action.data == {
        "checkpointId": checkpoint.id,
        "worldRevision": preview.preview.worldRevision,
    }
    actor.permissions.discard("world.checkpoint.restore")
    denied = await request(
        world,
        actor,
        "restore",
        checkpointId=checkpoint.id,
        worldRevision=preview.preview.worldRevision,
    )
    assert not denied.ok
    assert denied.checkpointUi is not None
    assert not denied.checkpointUi["pages"]["confirm"]
    assert [row["id"] for row in denied.checkpointUi["pages"]["preview"]] == ["summary"]
    assert not world.transport.packets_of_type(actor, WorldRestoredPacket)


async def request(
    world: World, client, action: str, **fields
) -> CheckpointResultPacket:
    """Send one client request and return its typed private response."""
    request_id = fields.pop("requestId", "test-checkpoint-request")
    await world.server._handle_message(
        client,
        json.dumps(
            {
                "type": "checkpoint_action",
                "requestId": request_id,
                "intent": {
                    "id": action,
                    "data": {
                        key: str(value)
                        for key, value in fields.items()
                        if key != "label"
                    },
                },
                **({"value": fields["label"]} if "label" in fields else {}),
            }
        ),
    )
    return world.transport.last_packet_of_type(client, CheckpointResultPacket)


@pytest.mark.asyncio
async def test_revoked_client_cannot_publish_a_queued_checkpoint(
    make_world, tmp_path: Path
):
    world = make_world(state_file=tmp_path / "items.json")
    client = world.join("Builder", permissions={"world.checkpoint.capture"})
    started = asyncio.Event()

    async def capture() -> None:
        started.set()
        await world.server._handle_message(
            client,
            json.dumps(
                {
                    "type": "checkpoint_action",
                    "requestId": "queued",
                    "intent": {"id": "capture", "data": {}},
                    "value": "Queued",
                }
            ),
        )

    async with world.server._world_gate.operation():
        pending = asyncio.create_task(capture())
        await started.wait()
        assert not pending.done()
        client.revoked = True

    await pending
    assert world.server.world_store.list_checkpoints(0)["checkpoints"] == []


@pytest.mark.asyncio
async def test_capture_preview_restore_and_restart(make_world, tmp_path: Path):
    world = make_world(
        state_file=tmp_path / "items.json",
        structure_presets={"brick": {"title": "Wall", "movementBlocked": True}},
    )
    owner = world.join("Owner", x=4, y=4)
    guest = world.join("Guest", permissions=set())
    wall = world.server.structure_service.add_wall(
        owner, preset_id="brick", direction="north"
    )
    captured = await request(
        world, owner, "capture", label="Before studio remodel", requestId="capture-1"
    )
    assert captured.requestId == "capture-1"
    assert captured.ok and captured.checkpoints
    identifier = captured.checkpoints[0].id
    assert captured.checkpoints[0].counts["structures"] == 1
    world.server.structure_service.remove(wall.id)
    preview = await request(world, owner, "preview", checkpointId=identifier)
    assert preview.ok and preview.preview
    assert preview.preview.changes["structures"].added == 1
    restored = await request(
        world,
        owner,
        "restore",
        checkpointId=identifier,
        worldRevision=preview.preview.worldRevision,
    )
    assert restored.ok
    assert wall.id in world.server.structure_service.structures
    for client in (owner, guest):
        hydration = world.transport.last_packet_of_type(client, WorldRestoredPacket)
        assert hydration.structures[0]["id"] == wall.id
    reloaded = make_world(
        state_file=tmp_path / "items.json",
        structure_presets={"brick": {"title": "Wall", "movementBlocked": True}},
    )
    assert wall.id in reloaded.server.structure_service.structures
    listed = await request(world, owner, "list")
    assert listed.ok and listed.checkpoints and len(listed.checkpoints) == 2


@pytest.mark.asyncio
async def test_permissions_and_stale_restore_are_enforced(make_world, tmp_path: Path):
    world = make_world(state_file=tmp_path / "items.json")
    capturer = world.join("Builder", permissions={"world.checkpoint.capture"})
    viewer = world.join("Viewer", permissions={"world.checkpoint.view"})
    admin = world.join("Admin")
    saved = await request(world, capturer, "capture", label="Empty")
    assert saved.ok and saved.checkpoints
    identifier = saved.checkpoints[0].id
    assert not (await request(world, capturer, "list")).ok
    assert not (await request(world, viewer, "capture")).ok
    preview = await request(world, viewer, "preview", checkpointId=identifier)
    assert preview.ok and preview.preview
    assert not (
        await request(
            world,
            viewer,
            "restore",
            checkpointId=identifier,
            worldRevision=preview.preview.worldRevision,
        )
    ).ok
    world.server.item_service.dataset(PIANO_SONGS).songs["new-song"] = {
        "title": "New song"
    }
    world.server._request_state_save()
    pending_save = world.server._pending_state_save_handle
    failed = await request(
        world,
        admin,
        "restore",
        checkpointId=identifier,
        worldRevision=preview.preview.worldRevision,
    )
    assert not failed.ok
    assert failed.preview is not None
    assert failed.preview.worldRevision != preview.preview.worldRevision
    assert "new-song" in world.server.item_service.dataset(PIANO_SONGS).songs
    assert world.server._pending_state_save_handle is pending_save
    assert not world.transport.packets_of_type(admin, WorldRestoredPacket)


@pytest.mark.asyncio
async def test_checkpoint_failure_returns_message_without_live_changes(
    make_world, tmp_path: Path, monkeypatch
):
    world = make_world(state_file=tmp_path / "items.json")
    owner = world.join("Owner")

    def fail(*args):
        raise OSError("Disk full")

    monkeypatch.setattr(world.server.world_store, "capture", fail)
    result = await request(world, owner, "capture")
    assert not result.ok
    assert result.message == "Checkpoint storage failed. Please check the server log."
    assert world.server.item_service.items == {}


@pytest.mark.asyncio
async def test_multiplayer_restore_drains_peer_intents_and_retires_delayed_travel(
    make_world, tmp_path: Path, monkeypatch
):
    world = make_world(state_file=tmp_path / "items.json")
    server = world.server
    owner, editor, walker, traveler = [
        world.join(name, x=12, y=12)
        for name in ("Builder", "Editor", "Walker", "Traveler")
    ]
    widget = server.item_service.default_item(owner, "widget")
    pad = make_teleporter(server, owner)
    set_shown_variable(pad, "destination", "20, 21, 0")
    server.item_service.add_item(widget)
    server.item_service.add_item(pad)
    original_title = widget.title

    async def send(actor, packet_type, **fields):
        await server._handle_message(actor, json.dumps({"type": packet_type, **fields}))

    async def edit(version, title):
        await send(
            editor,
            "item_update",
            itemId=widget.id,
            fieldEdit={
                "field": "title",
                "operation": "set",
                "value": title,
                "expectedVersion": version,
            },
        )
        return world.transport.last_packet_of_type(editor, ItemActionResultPacket)

    saved = await request(world, owner, "capture", label="Original layout")
    assert saved.ok and saved.checkpoints
    identifier = saved.checkpoints[0].id
    preview = await request(world, owner, "preview", checkpointId=identifier)
    assert preview.preview
    assert (await edit(widget.version, "New layout")).ok
    edited_version = widget.version
    refused = await request(
        world,
        owner,
        "restore",
        checkpointId=identifier,
        worldRevision=preview.preview.worldRevision,
    )
    assert not refused.ok and refused.preview
    assert "world changed" in refused.message.lower()
    assert server.items[widget.id].title == "New layout"

    travel_release = asyncio.Event()

    async def wait_midpoint(_delay):
        await travel_release.wait()

    monkeypatch.setattr(server.item_runtime.teleport, "_sleep", wait_midpoint)
    await send(traveler, "item_use", itemId=pad.id)
    await server.item_runtime.rules.settle()
    assert server.item_runtime.teleport.is_active(traveler)
    travel_task = server.item_runtime.teleport._tasks[traveler.id]
    entered, release = asyncio.Event(), asyncio.Event()
    deliver = world.transport.deliver

    async def pause_snapshot(client, packet):
        if client is owner and isinstance(packet, WorldRestoredPacket):
            entered.set()
            await release.wait()
        return await deliver(client, packet)

    async def disconnect():
        traveler.revoked = True
        async with server._world_gate.operation():
            await server._disconnect_client(traveler)

    monkeypatch.setattr(world.transport, "deliver", pause_snapshot)
    world.transport.clear()
    restore = asyncio.create_task(
        request(
            world,
            owner,
            "restore",
            checkpointId=identifier,
            worldRevision=refused.preview.worldRevision,
        )
    )
    try:
        async with asyncio.timeout(5):
            await entered.wait()
        restore.cancel()
        queued_edit = asyncio.create_task(edit(edited_version, "Stale menu"))
        move = asyncio.create_task(send(walker, "move", dx=1, dy=0))
        left = asyncio.create_task(disconnect())
        await asyncio.sleep(0)
        assert not any(task.done() for task in (restore, queued_edit, move, left))
        assert (walker.x, walker.y) == (12, 12)
    finally:
        release.set()
        travel_release.set()
    with pytest.raises(asyncio.CancelledError):
        await restore
    edited, _, _ = await asyncio.gather(queued_edit, move, left)
    assert not edited.ok
    assert world.transport.last_packet_of_type(owner, CheckpointResultPacket).ok
    assert server.items[widget.id].title == original_title
    assert (walker.x, walker.y, walker.z) == (13, 12, 0)
    assert (traveler.x, traveler.y, traveler.z) == (12, 12, 0)
    assert traveler.websocket not in server.clients
    assert travel_task.done() and not server.item_runtime.teleport.is_active(traveler)
    assert not world.transport.packets_of_type(traveler, TeleportTransitionPacket)
    observed = [
        packet.type
        for packet in world.transport.packets_to(editor)
        if isinstance(packet, WorldRestoredPacket)
        or (isinstance(packet, BroadcastPositionPacket) and packet.id == walker.id)
    ]
    assert observed == ["world_restored", "update_position"]
    assert (await edit(server.items[widget.id].version, "Fresh menu")).ok
    assert server.items[widget.id].title == "Fresh menu"


@pytest.mark.asyncio
@pytest.mark.parametrize("permissions", [set(), {"world.checkpoint.capture"}])
async def test_unauthorized_or_rate_limited_request_never_acquires_world_gate(
    make_world, monkeypatch, permissions
):
    world = make_world()
    owner = world.join("Owner", permissions=permissions)

    def unexpected_gate(**kwargs):
        raise AssertionError("Rejected checkpoint must not acquire the world gate")

    monkeypatch.setattr(world.server._world_gate, "operation", unexpected_gate)
    monkeypatch.setattr(world.server, "_consume_rate_limit", lambda *args: False)
    result = await request(world, owner, "capture")
    assert not result.ok
