"""Stackable items: merging, partial drop and hand, issuing and keeping quantities."""

from __future__ import annotations

import json

from app.auth_service import DEFAULT_ROLE_PERMISSIONS
from app.models import ItemActionResultPacket, ItemInteractionResultPacket
from app.protocol_models.audio import WorldSoundPacket

from .conftest import World
from .test_create_item_rule import create
from .test_item_rules import chat, place, rule, use

USER = DEFAULT_ROLE_PERMISSIONS["user"]


async def send(world: World, client, packet: dict) -> ItemActionResultPacket:
    await world.server._handle_message(client, json.dumps(packet))
    return world.transport.packets_of_type(client, ItemActionResultPacket)[-1]


def ticket(world: World, owner, quantity=1, **changes):
    item = place(world, owner, title="Ticket")
    item.title, item.stackable, item.quantity = "Ticket", True, quantity
    for key, value in changes.items():
        setattr(item, key, value)
    return item


def held(world: World, client):
    return world.server.item_service.find_carried_items(client.id)


def units(world: World) -> int:
    return sum(
        i.quantity
        for i in world.server.item_service.items.values()
        if i.title == "Ticket"
    )


def acquisition_sounds(world: World, client) -> list[WorldSoundPacket]:
    return [
        packet
        for packet in world.transport.packets_of_type(client, WorldSoundPacket)
        if packet.sound == "/sounds/item_pickup.ogg"
    ]


async def test_compatible_stacks_merge_on_pickup_even_with_full_hands(world: World):
    world.server.max_carried_items = 1
    owner = world.join("Owner", permissions=USER, x=4, y=4)
    observer = world.join("Observer", x=4, y=5)
    distant = world.join("Distant", x=1000, y=1000)
    first, second = ticket(world, owner, 3), ticket(world, owner, 2)
    assert (await send(world, owner, {"type": "item_pickup", "itemId": first.id})).ok
    sound = acquisition_sounds(world, owner)
    assert len(sound) == 1
    assert sound[0].actorId == owner.id and sound[0].localFeedback
    nearby = acquisition_sounds(world, observer)
    assert len(nearby) == 1
    assert nearby[0].playbackId == sound[0].playbackId
    assert nearby[0].acousticAdmission == "accepted"
    plan = nearby[0].acousticPlan
    assert plan is not None and plan.id == f"sound:{sound[0].playbackId}"
    assert acquisition_sounds(world, distant) == []
    assert (await send(world, owner, {"type": "item_pickup", "itemId": first.id})).ok
    assert len(acquisition_sounds(world, owner)) == 1
    assert len(acquisition_sounds(world, observer)) == 1
    picked = await send(world, owner, {"type": "item_pickup", "itemId": second.id})
    assert picked.message == "Picked up Ticket, 2. You now have 5."
    assert [i.quantity for i in held(world, owner)] == [5]
    assert second.id not in world.server.item_service.items
    assert len(acquisition_sounds(world, owner)) == 2

    # Different title, rule variables or no stacking keep items apart, and need a slot.
    for odd in (
        ticket(world, owner, title="Raffle ticket"),
        ticket(world, owner, ruleState={"vars": {"punched": True}}),
        ticket(world, owner, stackable=False),
    ):
        refused = await send(world, owner, {"type": "item_pickup", "itemId": odd.id})
        assert not refused.ok and "carry at most 1" in refused.message
    assert len(acquisition_sounds(world, owner)) == 2
    assert len(acquisition_sounds(world, observer)) == 2
    assert acquisition_sounds(world, distant) == []
    assert units(world) == 7  # 5 held, 2 loose; the raffle ticket is another item


async def test_partial_drop_and_hand_split_and_merge_conserving_units(
    make_world, tmp_path
):
    path = tmp_path / "items.json"
    world = make_world(state_file=path)
    owner = world.join("Owner", permissions=USER, x=4, y=4)
    friend = world.join("Friend", permissions=USER | {"item.pickup_drop.any"}, x=5, y=4)
    stack = ticket(world, owner, 5, sourceId="machine")
    await send(world, owner, {"type": "item_pickup", "itemId": stack.id})

    # A direct request drops part of the stack as a fresh item with the same provenance.
    dropped = await send(
        world, owner, {"type": "item_drop", "itemId": stack.id, "quantity": 2}
    )
    assert dropped.ok and dropped.message.startswith("Dropped Ticket, 2 at 4, 4, 0")
    piece = world.server.item_service.items[dropped.itemId]
    assert piece.id != stack.id and (piece.quantity, piece.sourceId) == (2, "machine")
    assert piece.carrierId is None and stack.quantity == 3
    too_many = await send(
        world, owner, {"type": "item_drop", "itemId": stack.id, "quantity": 4}
    )
    assert too_many.message == "You only have 3."

    # Without a quantity the grid asks, offering the whole stack; a bad answer is refused.
    await world.server._handle_message(
        owner,
        json.dumps(
            {"type": "item_hand", "itemId": stack.id, "targetUserId": friend.user_id}
        ),
    )
    asked = world.transport.packets_of_type(owner, ItemInteractionResultPacket)[-1]
    assert asked.view.title == "Hand how many of Ticket? 1 to 3."
    assert asked.view.value == "3"

    async def answer(value: str) -> ItemInteractionResultPacket:
        await world.server._handle_message(
            owner,
            json.dumps(
                {
                    "type": "item_interaction",
                    "itemId": stack.id,
                    "sessionId": asked.sessionId,
                    "requestId": "q",
                    "action": asked.view.submit.model_dump(),
                    "value": value,
                }
            ),
        )
        return world.transport.packets_of_type(owner, ItemInteractionResultPacket)[-1]

    assert (await answer("9")).message == "Enter a whole number from 1 to 3."
    assert len(acquisition_sounds(world, friend)) == 1
    assert (await answer("1")).ok
    handed = held(world, friend)
    assert [(i.quantity, i.createdBy) for i in handed] == [(1, owner.user_id)]
    assert len(acquisition_sounds(world, friend)) == 2
    cue = acquisition_sounds(world, friend)[-1]
    assert cue.actorId == friend.id and cue.localFeedback
    assert len(acquisition_sounds(world, owner)) == 2
    assert acquisition_sounds(world, owner)[-1].playbackId == cue.playbackId
    # Handing more of the same stack joins the friend's.
    await send(
        world,
        owner,
        {
            "type": "item_hand",
            "itemId": stack.id,
            "targetUserId": friend.user_id,
            "quantity": 1,
        },
    )
    assert [i.quantity for i in held(world, friend)] == [2] and stack.quantity == 1
    assert len(acquisition_sounds(world, friend)) == 3
    # A single item drops without asking.
    assert (await send(world, owner, {"type": "item_drop", "itemId": stack.id})).ok
    assert units(world) == 5
    assert len(acquisition_sounds(world, owner)) == 3
    assert len(acquisition_sounds(world, friend)) == 3

    # Quantities survive a restart, the friend's stack still held by their account.
    world.server.item_service.save_state()
    restored = list(make_world(state_file=path).server.item_service.all_items())
    assert sorted(i.quantity for i in restored if i.title == "Ticket") == [
        1,
        2,
        2,
    ]


async def test_whole_item_hand_cues_the_receiver_and_nearby_after_success(world: World):
    owner = world.join("Owner", permissions=USER, x=4, y=4)
    friend = world.join(
        "Friend", permissions=USER | {"item.pickup_drop.any"}, x=20, y=20
    )
    observer = world.join("Observer", x=4, y=5)
    item = ticket(world, owner, stackable=False, carrierId=owner.id)
    request = {
        "type": "item_hand",
        "itemId": item.id,
        "targetUserId": friend.user_id,
    }

    assert not (await send(world, owner, request)).ok
    assert acquisition_sounds(world, friend) == []
    friend.x, friend.y = 5, 4
    assert (await send(world, owner, request)).ok
    assert item.carrierId == friend.id
    cues = acquisition_sounds(world, friend)
    assert len(cues) == 1
    assert cues[0].actorId == friend.id and cues[0].localFeedback
    for nearby in (owner, observer):
        heard = acquisition_sounds(world, nearby)
        assert len(heard) == 1
        assert heard[0].playbackId == cues[0].playbackId
        assert heard[0].acousticAdmission == "accepted"
        plan = heard[0].acousticPlan
        assert plan is not None and plan.id == f"sound:{cues[0].playbackId}"


async def test_create_item_issues_one_stack_and_tops_it_up(world: World):
    world.server.max_carried_items = 1
    issuer = world.join("Issuer", x=3, y=3)
    source = ticket(world, issuer)
    machine = place(
        world, issuer, rules=[rule([create(source, 4)], author=issuer.user_id)]
    )
    machine.x, machine.y = 10, 10
    player = world.join("Player", permissions=USER, x=10, y=10)

    await use(world, player, machine)
    assert [i.quantity for i in held(world, player)] == [4]
    await use(world, player, machine)
    assert [i.quantity for i in held(world, player)] == [8]
    assert chat(world, player)[-1] == "You received 4 Ticket. You now have 8."
    # With full hands and nothing to join, the new stack is set down whole.
    held(world, player)[0].ruleState = {"vars": {"punched": True}}
    await use(world, player, machine)
    feet = [
        i
        for i in world.server.item_service.items.values()
        if i.sourceId and i.carrierId is None
    ]
    assert [i.quantity for i in feet] == [4]
    assert chat(world, player)[-1].endswith("so 4 were set down at your feet.")


async def test_stackable_setting_and_inspect(world: World):
    owner = world.join("Owner", permissions=USER, x=4, y=4)
    item = place(world, owner)

    async def set_stackable(value: bool):
        return await send(
            world,
            owner,
            {
                "type": "item_update",
                "itemId": item.id,
                "fieldEdit": {
                    "field": "stackable",
                    "operation": "set",
                    "value": value,
                    "expectedVersion": item.version,
                },
            },
        )

    assert (await set_stackable(True)).ok and item.stackable
    item.quantity = 3
    shown = world.server.item_runtime.outbound_item(item)
    assert {"id": "quantity", "displayValue": "3"} in (shown.inspectFields or [])
    refused = await set_stackable(False)
    assert not refused.ok and "all but one" in refused.message
    deleted = await send(world, owner, {"type": "item_delete", "itemId": item.id})
    assert deleted.ok and deleted.message.endswith(", 3 (widget).")
