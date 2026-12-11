"""Linked item identities remain stable while active rules refer to them."""

from app.inventory import InventoryPlan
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


async def test_linked_reward_top_up_skips_reference_scans_for_issuance_probe(
    world, monkeypatch
):
    issuer, source, dispenser = issue_setup(world, quantity=5_000)
    source.stackable = True
    dispenser.x, dispenser.y = 10, 10
    player = world.join("Player", permissions=USER, x=10, y=10)
    await use(world, player, dispenser)
    service = world.server.item_service
    inventory = world.server.item_runtime.inventory
    plan = InventoryPlan()

    def unexpected_lookup(*_args):
        raise AssertionError(
            "Topping up a stack must not look up references to a temporary item."
        )

    with monkeypatch.context() as planning:
        planning.setattr(service, "has_active_reference_to", unexpected_lookup)
        planning.setattr(service, "all_items", unexpected_lookup)
        assert (
            inventory.plan_issue(
                plan, source.id, player, issuer.user_id, "inventory", 5_000, dispenser
            )
            is None
        )
    assert await inventory.apply(plan) is None

    [stack] = held(world, player)
    assert stack.quantity == 10_000


async def test_rule_target_index_tracks_shared_rule_edits_and_referrer_removal(world):
    builder = world.join("Builder", x=4, y=4)
    target = place(world, builder)
    source = place(world, builder, rules=[rule([create(target)])])
    second = place(world, builder)
    service = world.server.item_service
    definition = ItemDefinition.from_item(source)
    service.attach_definition(source, definition)
    service.attach_definition(second, definition)
    assert service.has_active_reference_to(target.id)

    service.remove_item(source.id)
    assert service.has_active_reference_to(target.id)
    await world.server.item_runtime.edit_authored_params(builder, second, {"rules": []})
    assert not service.has_active_reference_to(target.id)


async def test_offline_rule_reference_index_survives_restore_and_protects_identity(
    make_world, tmp_path
):
    world = make_world(state_file=tmp_path / "items.json")
    owner = world.join("Owner", permissions=USER, x=4, y=4)
    referrer_owner = world.join("Referrer", permissions=USER, x=4, y=4)
    world.server.max_carried_items = 1
    first = ticket(world, owner, 3, sourceId="shared source")
    referenced = ticket(world, owner, 2, sourceId="shared source")
    definition = ItemDefinition.from_item(first)
    service = world.server.item_service
    service.attach_definition(first, definition)
    service.attach_definition(referenced, definition)
    referrer = place(
        world,
        referrer_owner,
        rules=[rule([create(referenced)], author=referrer_owner.user_id)],
    )
    assert (
        await send(
            world,
            referrer_owner,
            {"type": "item_pickup", "itemId": referrer.id},
        )
    ).ok
    service.stow_carried_items(referrer_owner)
    service.restore_state(service.dump_state())

    restored_reference = service.find_item(referenced.id)
    assert restored_reference is not None
    assert service.has_active_reference_to(referenced.id)
    assert (await send(world, owner, {"type": "item_pickup", "itemId": first.id})).ok
    refused = await send(world, owner, {"type": "item_pickup", "itemId": referenced.id})

    assert not refused.ok and "carry at most 1" in refused.message
    assert service.find_item(referenced.id) is restored_reference
    assert held(world, owner)[0].id == first.id
