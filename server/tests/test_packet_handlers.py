"""Request ownership and common session boundaries survive typed domain dispatch."""

import asyncio
import json
from types import SimpleNamespace
from typing import Literal

import pytest

import app.item_runtime as item_runtime
from app.packet_handlers import PacketHandlers
from app.protocol_models.common import BasePacket
from app.protocol_models.items import ItemUsePacket
from app.protocol_models.player import MovePacket
from app.protocol_models.player import LocateResultPacket


class UseShadow(BasePacket):
    type: Literal["item_use"] = "item_use"


async def handle(client, packet):
    pass


def test_discriminator_owner_cannot_be_shadowed_by_another_model():
    handlers = PacketHandlers()
    handlers.register(ItemUsePacket, handle, owner="items")
    with pytest.raises(ValueError, match="belongs to items"):
        handlers.register(UseShadow, handle, owner="another package")


@pytest.mark.parametrize("model", [ItemUsePacket, MovePacket])
def test_runtime_packages_cannot_claim_generic_or_other_domain_requests(
    world, monkeypatch, model
):
    create = item_runtime.create_item_runtimes

    def packages(services):
        runtimes = create(services)
        runtimes.runtimes["shadow"] = SimpleNamespace(
            shutdown=shutdown,
            packet_handlers=lambda _services: {model: handle},
        )
        return runtimes

    async def shutdown():
        pass

    monkeypatch.setattr(item_runtime, "create_item_runtimes", packages)
    with pytest.raises(ValueError, match="belongs to items|item-domain request"):
        item_runtime.ItemRuntime(world.server)


@pytest.mark.parametrize(
    "field,value",
    [
        ("revoked", True),
        ("session_replaced", True),
        ("authenticated", False),
        ("world_ready", False),
    ],
)
async def test_builtin_request_rechecks_session_after_waiting_for_checkpoint(
    world, field, value
):
    actor = world.join("Builder")
    item = world.server.item_service.default_item(actor, "widget")
    world.server.item_service.add_item(item)
    before = item.model_copy(deep=True)
    async with world.server._world_gate.operation(exclusive=True):
        task = asyncio.create_task(
            world.server._handle_message(
                actor, json.dumps({"type": "item_use", "itemId": item.id})
            )
        )
        await asyncio.sleep(0)
        assert not task.done()
        setattr(actor, field, value)
    await task
    assert item == before
    assert not world.transport.packets_to(actor)


async def test_location_query_observes_committed_world_after_checkpoint(world):
    actor = world.join("Reader", x=0, y=0)
    peer = world.join("Target", x=1, y=1)
    async with world.server._world_gate.operation(exclusive=True):
        task = asyncio.create_task(
            world.server._handle_message(
                actor, json.dumps({"type": "locate", "kind": "user"})
            )
        )
        await asyncio.sleep(0)
        assert not task.done()
        peer.x, peer.y = 8, 9
    await task
    result = world.transport.last_packet_of_type(actor, LocateResultPacket)
    assert result.target is not None
    assert (result.target.id, result.target.x, result.target.y) == (peer.id, 8, 9)
