"""Carried items stay with the account across logout, reconnect, replacement and restart."""

import asyncio
import json
from pathlib import Path
from typing import cast

import pytest
from websockets.asyncio.server import ServerConnection

from app.models import CheckpointResultPacket, WelcomePacket
from app.protocol_models.audio import WorldSoundPacket
from app.protocol_models.items import ItemRemovePacket, ItemUpsertPacket
from .conftest import World


class Socket:
    remote_address = ("198.51.100.9", 12345)
    closed = False

    async def close(self):
        self.closed = True


async def packet(world: World, client, **body) -> None:
    await world.server._handle_message(client, json.dumps(body))


async def enter(world: World, username: str, *, register: bool = False):
    client = world.connect("visitor", websocket=cast(ServerConnection, Socket()))
    await packet(
        world,
        client,
        type="auth_register" if register else "auth_login",
        username=username,
        password="password99",
    )
    await packet(world, client, type="welcome_ready")
    assert client.world_ready
    return client


def grid_at(make_world, tmp_path: Path, monkeypatch) -> World:
    world = make_world(
        auth_db_path=tmp_path / "auth.db", state_file=tmp_path / "world.json"
    )
    monkeypatch.setattr(
        world.server.admission, "failure_jitter", lambda: asyncio.sleep(0)
    )
    return world


def hold(world: World, holder, owner, *, quantity: int = 1):
    """Put a new widget owned by `owner` in `holder`'s hands, as a pickup would."""
    item = world.server.item_service.default_item(owner, "widget")
    item.carrierId = holder.id
    item.quantity = quantity
    item.stackable = quantity > 1
    item.ruleState = {"vars": {"count": 3}}
    item.x, item.y, item.z = holder.x, holder.y, holder.z
    world.server.item_service.add_item(item)
    return item


async def retire(world: World) -> None:
    for task in list(world.server.admission.retirement_tasks):
        task.cancel()
    await asyncio.gather(
        *world.server.admission.retirement_tasks, return_exceptions=True
    )


@pytest.mark.asyncio
async def test_carried_items_leave_with_the_player_and_return_at_login(
    make_world, tmp_path, monkeypatch
):
    world = grid_at(make_world, tmp_path, monkeypatch)
    observer = world.join("Observer", x=21, y=20)
    keeper = await enter(world, "keeper", register=True)
    ticket = hold(world, keeper, observer, quantity=5)
    widget = hold(world, keeper, keeper)
    square = (keeper.x, keeper.y, keeper.z)

    await world.server._disconnect_client(keeper)

    # Offline, the items are nowhere in the world: not on the square, not listed.
    assert ticket.id not in world.server.items and widget.id not in world.server.items
    assert world.server.item_service.items_on_square(*square) == []
    removed = {
        p.itemId for p in world.transport.packets_of_type(observer, ItemRemovePacket)
    }
    assert removed == {ticket.id, widget.id}
    await packet(world, observer, type="item_pickup", itemId=ticket.id)
    assert ticket.id not in world.server.items

    world.transport.clear()
    again = await enter(world, "keeper")
    held = world.server.item_service.find_carried_items(again.id)
    assert {item.id for item in held} == {ticket.id, widget.id}
    back = world.server.items[ticket.id]
    assert (back.quantity, back.createdBy, back.ruleState) == (
        5,
        observer.user_id,
        {"vars": {"count": 3}},
    )
    assert (back.x, back.y, back.z) == (again.x, again.y, again.z)
    welcome = world.transport.last_packet_of_type(again, WelcomePacket)
    assert {i["id"] for i in welcome.items if i.get("carrierId") == again.id} == {
        ticket.id,
        widget.id,
    }
    upserts = world.transport.packets_of_type(observer, ItemUpsertPacket)
    assert {p.item.id for p in upserts if p.item.carrierId == again.id} == {
        ticket.id,
        widget.id,
    }
    assert not any(
        packet.sound == "/sounds/item_pickup.ogg"
        for recipient in (again, observer)
        for packet in world.transport.packets_of_type(recipient, WorldSoundPacket)
    )
    await retire(world)


@pytest.mark.asyncio
async def test_a_replacing_login_takes_over_the_inventory(
    make_world, tmp_path, monkeypatch
):
    world = grid_at(make_world, tmp_path, monkeypatch)
    first = await enter(world, "keeper", register=True)
    item = hold(world, first, first)
    second = await enter(world, "keeper")
    assert first.revoked
    assert world.server.items[item.id].carrierId == second.id
    await packet(world, first, type="item_drop", itemId=item.id, x=0, y=0, z=0)
    assert world.server.items[item.id].carrierId == second.id
    await retire(world)


@pytest.mark.asyncio
async def test_inventory_survives_a_restart_while_held(
    make_world, tmp_path, monkeypatch
):
    world = grid_at(make_world, tmp_path, monkeypatch)
    keeper = await enter(world, "keeper", register=True)
    item = hold(world, keeper, keeper, quantity=4)
    # Saved while still held, as at shutdown.
    world.server._flush_state_save()
    world.server.item_service.save_state()
    await retire(world)
    world.server.auth_service.close()

    restarted = grid_at(make_world, tmp_path, monkeypatch)
    assert item.id not in restarted.server.items
    again = await enter(restarted, "keeper")
    back = restarted.server.items[item.id]
    assert (back.carrierId, back.quantity) == (again.id, 4)
    assert not any(
        packet.sound == "/sounds/item_pickup.ogg"
        for packet in restarted.transport.packets_of_type(again, WorldSoundPacket)
    )
    await retire(restarted)


async def checkpoint(world: World, admin, action, label=None, **body):
    world.transport.clear()
    await packet(
        world,
        admin,
        type="checkpoint_action",
        requestId="inventory-checkpoint",
        intent={"id": action, "data": body},
        value=label,
    )
    return world.transport.last_packet_of_type(admin, CheckpointResultPacket)


@pytest.mark.asyncio
async def test_a_restore_returns_the_checkpoint_inventory_to_its_accounts(
    make_world, tmp_path, monkeypatch
):
    world = grid_at(make_world, tmp_path, monkeypatch)
    admin = world.join("Admin", x=21, y=20)
    away = await enter(world, "away", register=True)
    left = hold(world, away, away)
    await world.server._disconnect_client(away)
    keeper = await enter(world, "keeper", register=True)
    kept = hold(world, keeper, keeper)
    captured = await checkpoint(world, admin, action="capture", label="Held")
    checkpoint_id = captured.checkpoints[0].id
    world.server.item_runtime.forget_item(kept)
    later = hold(world, keeper, keeper)

    preview = await checkpoint(
        world, admin, action="preview", checkpointId=checkpoint_id
    )
    restored = await checkpoint(
        world,
        admin,
        action="restore",
        checkpointId=checkpoint_id,
        worldRevision=preview.preview.worldRevision,
    )
    assert restored.ok
    # The online holder carries what the checkpoint says; the offline one still waits.
    carried = world.server.item_service.find_carried_items(keeper.id)
    assert [item.id for item in carried] == [kept.id]
    assert later.id not in world.server.items
    assert [i.id for i in world.server.item_service.stowed[away.user_id]] == [left.id]
    await retire(world)


@pytest.mark.asyncio
async def test_items_held_offline_still_count_toward_their_owners_limit(
    make_world, tmp_path, monkeypatch
):
    world = grid_at(make_world, tmp_path, monkeypatch)
    owner = world.join("Owner")
    keeper = await enter(world, "keeper", register=True)
    hold(world, keeper, owner)
    await world.server._disconnect_client(keeper)
    assert world.server.item_runtime._owned_item_count(owner.user_id) == 1
    await retire(world)
