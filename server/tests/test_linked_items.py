"""Linked issuance shares world authoring and retains separate inventory state."""

import json

from app.item_rules.model import current_values

from .test_create_item_rule import USER, create, held, setup
from .test_item_playback import playlist
from .test_item_rules import place, rule, say, use
from .test_item_stacks import send


async def edit(world, actor, item, field, value):
    return await send(
        world,
        actor,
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


async def test_shared_description_updates_offline_stacks_and_later_rewards_merge(world):
    issuer, ticket, first = setup(world, quantity=5_000)
    ticket.stackable = True
    second = place(world, issuer, rules=[rule([create(ticket, 5_000)])])
    second.x, second.y = 12, 10
    player = world.join("Player", permissions=USER, x=10, y=10)
    other = world.join("Other", permissions=USER, x=12, y=10)

    await use(world, player, first)
    await use(world, other, second)
    [stack] = held(world, player)
    [offline] = world.server.item_service.stow_carried_items(other)
    assert stack.quantity == offline.quantity == 5_000

    result = await edit(
        world, issuer, ticket, "description", "Redeem at either machine."
    )
    assert result.ok
    assert (
        stack.params["description"]
        == offline.params["description"]
        == "Redeem at either machine."
    )
    player.x = 12
    await use(world, player, second)
    assert [(item.id, item.quantity) for item in held(world, player)] == [
        (stack.id, 10_000)
    ]
    saved = world.server.item_service.dump_state()
    assert len(saved["definitions"]) == 1
    assert (
        saved["definitions"][0]["params"]["description"] == "Redeem at either machine."
    )
    linked = [record for record in saved["items"] if record.get("definitionId")]
    assert {record["id"] for record in linked} == {ticket.id, stack.id, offline.id}
    assert all("description" not in record.get("params", {}) for record in linked)


async def test_owning_a_linked_reward_only_allows_independent_edits_after_detaching(
    world,
):
    issuer, source, machine = setup(world, quantity=1)
    player = world.join("Player", permissions=USER, x=10, y=10)
    assert (await edit(world, issuer, source, "copyMode", "linked")).ok
    await use(world, player, machine)
    [reward] = held(world, player)
    runtime = world.server.item_runtime
    assert reward.definitionId == source.definitionId
    assert "Edit item" in {
        offer.label for offer in runtime.available_actions(player, reward)
    }
    assert "Edit shared definition" not in {
        offer.label for offer in runtime.available_actions(player, reward)
    }

    denied = await edit(world, player, reward, "description", "My ticket")
    assert not denied.ok and "Detach" in denied.message
    assert (await edit(world, player, reward, "copyMode", "independent")).ok
    assert (await edit(world, player, reward, "description", "My ticket")).ok
    assert (await edit(world, issuer, source, "description", "New ticket")).ok
    assert reward.params["description"] == "My ticket"
    assert reward.sourceId == source.id
    assert reward.definitionId is None


async def test_a_shared_footprint_edit_is_refused_when_a_copy_cannot_fit(make_world):
    world = make_world(grid_size=41)
    issuer, source, machine = setup(world, quantity=1, destination="actor_square")
    player = world.join("Player", permissions=USER, x=10, y=10)
    assert (await edit(world, issuer, source, "copyMode", "linked")).ok
    await use(world, player, machine)
    reward = next(
        item for item in world.server.items.values() if item.sourceId == source.id
    )
    reward.x = 40

    refused = await edit(world, issuer, source, "width", 2)
    assert not refused.ok and "shared footprint" in refused.message
    assert source.endX is reward.endX is None


async def test_shared_rules_defaults_and_sound_keep_compatible_instance_values(world):
    issuer, source, machine = setup(world, quantity=1)
    source.params["ruleVariables"] = [
        {"name": "score", "valueType": "number", "initial": 1}
    ]
    player = world.join("Player", permissions=USER, x=10, y=10)
    other = world.join("Other", permissions=USER, x=10, y=10)
    assert (await edit(world, issuer, source, "copyMode", "linked")).ok
    await use(world, player, machine)
    await use(world, other, machine)
    [reward] = held(world, player)
    [offline] = world.server.item_service.stow_carried_items(other)
    reward.ruleState["vars"] = {"score": 7}
    offline.ruleState["vars"] = {"score": 11}

    runtime = world.server.item_runtime
    await runtime.edit_authored_params(
        issuer,
        source,
        {
            "rules": [rule([say("Score {var:score}")], author=issuer.user_id)],
            "ruleVariables": [
                {"name": "score", "valueType": "number", "max": 10, "initial": 2}
            ],
        },
    )
    reference = playlist(world)
    assert (await edit(world, issuer, source, "emitSound", reference)).ok
    assert reward.params["rules"] == offline.params["rules"] == source.params["rules"]
    assert reward.params["emitSound"] == offline.params["emitSound"] == reference
    assert current_values(reward) == {"score": 7}
    assert current_values(offline) == {"score": 2}


async def test_a_checkpoint_keeps_an_offline_copy_after_the_source_is_deleted(
    make_world, tmp_path
):
    path = tmp_path / "items.json"
    world = make_world(state_file=path)
    issuer, source, machine = setup(world, quantity=5_000)
    source.stackable = True
    player = world.join("Player", permissions=USER, x=10, y=10)
    await use(world, player, machine)
    service = world.server.item_service
    [reward] = service.stow_carried_items(player)
    assert (await edit(world, issuer, source, "title", "Reward ticket")).ok
    service.remove_item(source.id)

    store = world.server.world_store
    checkpoint = store.capture("Offline rewards", issuer.username)
    service.remove_item(reward.id)
    store.restore(checkpoint["id"], store.fingerprint(), issuer.username)
    restored = service.find_item(reward.id)
    assert restored is not None
    assert (restored.title, restored.sourceId, restored.quantity) == (
        "Reward ticket",
        source.id,
        5_000,
    )
    assert service.find_item(source.id) is None
    assert restored.definitionId == reward.definitionId


async def test_linked_sources_share_authored_values_and_keep_separate_stock(world):
    issuer, first, first_machine = setup(world, quantity=2)
    first.stackable = True
    service = world.server.item_service
    runtime = world.server.item_runtime
    linked_copy = next(
        offer
        for offer in runtime.available_actions(issuer, first)
        if offer.id == "duplicate_linked"
    )
    await world.server._handle_message(
        issuer,
        json.dumps(
            {
                "type": "item_interaction",
                "itemId": first.id,
                "requestId": "linked-copy",
                "action": linked_copy.executor.action.model_dump(),
            }
        ),
    )
    second = next(
        item
        for item in service.items.values()
        if item is not first and item.definitionId == first.definitionId
    )
    ordinary = await send(world, issuer, {"type": "item_duplicate", "itemId": first.id})
    independent = service.find_item(ordinary.itemId)
    assert independent.definitionId is None

    second_machine = place(world, issuer, rules=[rule([create(second, 3)])])
    second_machine.x, second_machine.y = 12, 10
    for source, parent, stock in (
        (first, first_machine, 5),
        (second, second_machine, 9),
    ):
        source.parentItemId = parent.id
        source.stock = stock
        service.add_item(source)

    player = world.join("Player", permissions=USER, x=10, y=10)
    await use(world, player, first_machine)
    player.x = 12
    await use(world, player, second_machine)
    assert {item.sourceId: item.quantity for item in held(world, player)} == {
        first.id: 2,
        second.id: 3,
    }
    assert (first.stock, second.stock) == (3, 6)
    assert all(item.definitionId == first.definitionId for item in held(world, player))
