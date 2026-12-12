"""Protected issued items: what their holder may do, and who manages the locks."""

from __future__ import annotations

import json

import pytest

from app.auth_service import DEFAULT_ROLE_PERMISSIONS
from app.models import ItemActionResultPacket

USER = DEFAULT_ROLE_PERMISSIONS["user"]
LOCKS = ("lockEdit", "lockDuplicate", "lockHandDrop", "lockTransfer")


async def send(world, client, packet: dict) -> ItemActionResultPacket:
    await world.server._handle_message(client, json.dumps(packet))
    return world.transport.packets_of_type(client, ItemActionResultPacket)[-1]


async def update(world, client, item, field, value):
    return await send(
        world,
        client,
        {
            "type": "item_update",
            "itemId": item.id,
            "fieldEdit": {
                "field": field,
                "operation": "set",
                "value": value,
                "expectedVersion": item.version,
            },
        },
    )


def offers(world, client, item) -> set[str]:
    return {a.id for a in world.server.item_runtime.available_actions(client, item)}


async def test_issued_item_locks_its_holder_but_not_its_issuer(make_world, tmp_path):
    path = tmp_path / "items.json"
    world = make_world(state_file=path)
    runtime = world.server.item_runtime
    issuer = world.join("Issuer", permissions=USER, x=5, y=5)
    # A real account: what a missing one held rests on the ground after a restart.
    account = world.server.auth_service.register("holder", "password99").user
    holder = world.join("Holder", permissions=USER, x=5, y=5, user_id=account.id)
    service = world.server.item_service
    ticket = service.default_item(issuer, "widget")
    ticket.title = "Ticket"
    service.add_item(ticket)

    # The owner sets the locks and becomes their authority.
    for field in LOCKS:
        assert (await update(world, issuer, ticket, field, True)).ok
    assert ticket.protection.authorityId == issuer.user_id
    shown = runtime.outbound_item(ticket)
    assert next(
        r["displayValue"] for r in shown.inspectFields if r["id"] == "protection"
    ) == (
        "locks editing, duplicating, handing and dropping, ownership transfer;"
        " managed by Issuer"
    )
    copy = await send(world, issuer, {"type": "item_duplicate", "itemId": ticket.id})
    assert copy.ok and service.items[copy.itemId].protection == ticket.protection
    issued = await send(
        world,
        issuer,
        {"type": "item_transfer", "itemId": ticket.id, "targetUserId": holder.user_id},
    )
    assert issued.ok and ticket.createdBy == holder.user_id

    # The holder owns it, may pick it up and delete it, and nothing else.
    assert (await send(world, holder, {"type": "item_pickup", "itemId": ticket.id})).ok
    assert offers(world, holder, ticket) - {"use"} == {"delete", "inspect"}
    refusals = {
        "update": await update(world, holder, ticket, "title", "Mine"),
        "lock": await update(world, holder, ticket, "lockEdit", False),
        "duplicate": await send(
            world, holder, {"type": "item_duplicate", "itemId": ticket.id}
        ),
        "drop": await send(world, holder, {"type": "item_drop", "itemId": ticket.id}),
        "hand": await send(
            world,
            holder,
            {"type": "item_hand", "itemId": ticket.id, "targetUserId": issuer.user_id},
        ),
        "transfer": await send(
            world,
            holder,
            {
                "type": "item_transfer",
                "itemId": ticket.id,
                "targetUserId": issuer.user_id,
            },
        ),
    }
    assert {k: r.message for k, r in refusals.items()} == {
        "update": "This item is protected from editing.",
        "lock": "This item is protected from editing.",
        "duplicate": "This item is protected from duplication.",
        "drop": "This item is protected from being handed or dropped.",
        "hand": "This item is protected from being handed or dropped.",
        "transfer": "This item is protected from ownership transfer.",
    }
    assert not any(r.ok for r in refusals.values())
    assert ticket.title == "Ticket" and ticket.carrierId == holder.id
    # Rules write fields through apply_field, which never changes protection.
    with pytest.raises(ValueError, match="can't be changed here"):
        runtime.apply_field(ticket, "lockEdit", False, ("rule", "rule"))
    assert ticket.createdBy == holder.user_id

    # A disconnect keeps it with the holder, out of the world until they return.
    assert await runtime.release_carried_items(holder) == [ticket]
    assert ticket.id not in world.server.items
    runtime.bind_inventory(holder)
    assert ticket.carrierId == holder.id
    # On the ground, as an older save would leave it, the issuer edits the
    # holder's copy and manages its locks; so does an administrator.
    ticket.carrierId = None
    assert "edit" in offers(world, issuer, ticket)
    assert (await update(world, issuer, ticket, "lockHandDrop", False)).ok
    admin = world.join("Admin", x=5, y=5)
    assert (await update(world, admin, ticket, "lockDuplicate", False)).ok
    assert (await send(world, holder, {"type": "item_pickup", "itemId": ticket.id})).ok
    assert {"drop", "hand", "duplicate"} <= offers(world, holder, ticket)
    assert "edit" not in offers(world, holder, ticket)

    # The locks survive a restart.
    service.save_state()
    # Still held, it waits for the holder's account.
    restarted = make_world(
        state_file=path, auth_db_path=world.server.auth_service.db_path
    )
    [restored] = restarted.server.item_service.stowed[holder.user_id]
    assert restored.protection == ticket.protection
    assert (restored.protection.edit, restored.protection.handDrop) == (True, False)

    # Deleting the holder's copy leaves the issuer's copy alone.
    gone = await send(world, holder, {"type": "item_delete", "itemId": ticket.id})
    assert gone.ok and ticket.id not in service.items and copy.itemId in service.items
