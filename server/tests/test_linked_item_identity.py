"""Linked item identities remain stable while active rules refer to them."""

from app.item_definitions import ItemDefinition

from .test_create_item_rule import create, setup as issue_setup
from .test_item_rules import place, rule, use
from .test_item_stacks import USER, held, send, ticket


async def test_pickup_does_not_merge_away_linked_item_named_by_a_rule(world):
    owner = world.join("Owner", permissions=USER, x=4, y=4)
    world.server.max_carried_items = 1
    first = ticket(world, owner, 3, sourceId="shared source")
    referenced = ticket(world, owner, 2, sourceId="shared source")
    definition = ItemDefinition.from_item(first)
    world.server.item_service.attach_definition(first, definition)
    world.server.item_service.attach_definition(referenced, definition)
    place(
        world,
        owner,
        rules=[rule([create(referenced)], author=owner.user_id)],
    )

    assert (await send(world, owner, {"type": "item_pickup", "itemId": first.id})).ok
    refused = await send(world, owner, {"type": "item_pickup", "itemId": referenced.id})

    assert not refused.ok and "carry at most 1" in refused.message
    assert held(world, owner) == [first]
    assert world.server.item_service.find_item(referenced.id) is referenced
    assert (first.quantity, referenced.quantity) == (3, 2)


async def test_split_linked_stack_keeps_definition_and_self_authority(world):
    _issuer, source, dispenser = issue_setup(world, quantity=5)
    source.stackable = True
    dispenser.x, dispenser.y = 10, 10
    player = world.join("Player", permissions=USER, x=10, y=10)
    await use(world, player, dispenser)
    [stack] = held(world, player)
    definition_id = stack.definitionId
    grant = stack.copyAuthority
    assert grant is not None and grant.rootId == stack.id

    dropped = await send(
        world,
        player,
        {"type": "item_drop", "itemId": stack.id, "quantity": 2},
    )

    assert dropped.ok
    piece = world.server.item_service.find_item(dropped.itemId)
    assert piece is not None
    assert piece.definitionId == definition_id
    assert piece.copyAuthority is not None
    assert (piece.copyAuthority.rootId, piece.copyAuthority.authorId) == (
        piece.id,
        grant.authorId,
    )
    assert stack.quantity == 3 and piece.quantity == 2
