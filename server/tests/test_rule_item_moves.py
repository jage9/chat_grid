"""Move item transfers existing identities through shared inventory commits."""

import pytest

from app.item_rules.registry import RuleContext, RuleSelection
from app.item_service import ItemService
from app.items.types.piano.songs import PIANO_SONGS
from app.protocol_models.audio import WorldSoundPacket
from app.protocol_models.items import ItemProtection
from .test_item_rules import chat, place, rule, say


def setup(world):
    actor = world.join(
        "Owner",
        permissions={"item.edit.own", "item.pickup_drop.own", "item.rules", "item.use"},
    )
    machine = place(world, actor)
    ctx = RuleContext(
        world.server.item_runtime.rules, machine, {"authorId": actor.user_id}, actor
    )
    return actor, machine, ctx


async def move(ctx, source, destination, **args):
    from app.item_rule_moves import move_rule_item

    return await move_rule_item(
        ctx, {"source": source.id, "destination": destination, "quantity": 0, **args}
    )


def test_world_issues_reports_missing_fixed_move_references(world):
    actor, machine, ctx = setup(world)
    machine.params["rules"] = [
        rule(
            [
                {
                    "kind": "move_item",
                    "args": {"source_from": "selected", "destination": "item_square"},
                },
                {
                    "kind": "move_item",
                    "args": {
                        "source": "missing",
                        "destination": "container",
                        "target": "missing",
                    },
                },
            ],
            author=actor.user_id,
        )
    ]
    assert ctx.engine.issues() == [
        f"{machine.title}, rule 1: Move item has no source item. Choose one for the move.",
        f"{machine.title}, rule 1: Move item has no target container. Choose one for the move.",
    ]


async def test_deposit_withdrawal_and_parent_moves_retain_whole_identity_and_stock(
    world,
):
    actor, machine, ctx = setup(world)
    service = world.server.item_service
    source = place(world, actor, description="Original")
    source.carrierId = actor.id
    source.stock = 4
    source.ruleState = {"vars": {"count": 8}}
    child = place(world, actor, item_type="piano", songId="item:retained")
    service.dataset(PIANO_SONGS).songs["item:retained"] = {"notes": []}
    child.parentItemId = source.id
    service.add_item(child)
    assert await move(ctx, source, "container", target=machine.id) is None
    assert service.find_item(source.id) is source
    assert source.parentItemId == machine.id
    assert source.carrierId is None
    assert service.root_item(child.id) is machine
    assert not world.transport.packets_of_type(actor, WorldSoundPacket)
    assert await move(ctx, source, "actor_inventory") is None
    assert source.carrierId == actor.id and source.parentItemId is None
    assert service.root_item(child.id) is source
    assert source.stock == 4 and source.ruleState == {"vars": {"count": 8}}
    assert source.params["description"] == "Original"
    assert source.createdBy == actor.user_id
    assert service.find_item(child.id) is child
    assert service.dataset(PIANO_SONGS).songs["item:retained"] == {"notes": []}
    assert [
        (cue.sound, cue.actorId, cue.localFeedback)
        for cue in world.transport.packets_of_type(actor, WorldSoundPacket)
    ] == [("/sounds/item_pickup.ogg", actor.id, True)]
    restored = ItemService()
    restored.restore_state(service.dump_state())
    assert restored.root_item(child.id).id == source.id
    assert restored.find_item(source.id).stock == 4
    assert restored.find_item(source.id).ruleState == source.ruleState


async def test_container_to_container_and_ground_moves_keep_identity(world):
    actor, machine, ctx = setup(world)
    source, target = place(world, actor), place(world, actor)
    source.parentItemId = machine.id
    world.server.item_service.add_item(source)
    assert await move(ctx, source, "container", target=target.id) is None
    assert source.parentItemId == target.id
    machine.x += 2
    assert await move(ctx, source, "item_square") is None
    assert (source.x, source.y, source.z) == (machine.x, machine.y, machine.z)
    assert source.parentItemId is None and source.carrierId is None


async def test_partial_stack_split_and_merge_use_actual_units_without_issuing_stock(
    world,
):
    actor, machine, ctx = setup(world)
    source = place(world, actor)
    source.stackable, source.quantity, source.stock = True, 10, 3
    source.parentItemId = machine.id
    world.server.item_service.add_item(source)
    assert await move(ctx, source, "actor_inventory", quantity=4) is None
    [piece] = world.server.item_service.find_carried_items(actor.id)
    assert piece.id != source.id
    assert (piece.quantity, source.quantity, source.stock, piece.stock) == (
        4,
        6,
        3,
        None,
    )
    assert piece.createdBy == source.createdBy
    piece.stock = 8
    assert await move(ctx, source, "actor_inventory", quantity=2) is None
    assert world.server.item_service.find_carried_items(actor.id) == [piece]
    assert (piece.quantity, source.quantity, source.stock) == (6, 4, 3)
    assert piece.stock == 8
    # The whole remainder joins the same compatible receiving identity too.
    assert await move(ctx, source, "actor_inventory") is None
    assert world.server.item_service.find_carried_items(actor.id) == [piece]
    assert piece.quantity == 10 and piece.stock == 8
    assert world.server.item_service.find_item(source.id) is None


@pytest.mark.parametrize("destination", ["actor_inventory", "selected_inventory"])
async def test_whole_stack_joins_at_full_capacity_and_fires_one_transition(
    world, destination
):
    actor, machine, ctx = setup(world)
    receiver = actor
    if destination == "selected_inventory":
        receiver = world.join(
            "Recipient", permissions={"item.pickup_drop.any", "item.use"}
        )
        ctx.selection = RuleSelection(
            "user", receiver.id, {"choices_from": "online_users"}
        )
    source = place(
        world,
        actor,
        rules=[
            rule([say("picked once", "actor")], when="picked_up", rule_id="pickup"),
            rule([say("handed once", "actor")], when="handed", rule_id="hand"),
        ],
    )
    source.stackable, source.quantity, source.sourceId, source.stock = (
        True,
        4,
        "issued-source",
        3,
    )
    target = source.model_copy(
        deep=True,
        update={
            "id": "receiving-stack",
            "carrierId": receiver.id,
            "quantity": 5,
            "stock": 8,
        },
    )
    world.server.item_service.add_item(target)
    if destination == "selected_inventory":
        source.carrierId = actor.id
    world.server.max_carried_items = 1
    world.transport.clear()
    assert await move(ctx, source, destination) is None
    await world.server.item_runtime.rules.settle()
    assert world.server.item_service.find_carried_items(receiver.id) == [target]
    assert world.server.item_service.find_item(source.id) is None
    assert (target.quantity, target.stock, target.sourceId, target.createdBy) == (
        9,
        8,
        "issued-source",
        actor.user_id,
    )
    if receiver is actor:
        assert chat(world, actor) == ["picked once"]
    else:
        assert chat(world, actor) == ["handed once"]
        assert chat(world, receiver) == []


@pytest.mark.parametrize("incompatible", ["provenance", "contents"])
async def test_full_inventory_refuses_whole_merges_that_shared_rules_exclude(
    world, incompatible
):
    actor, machine, ctx = setup(world)
    source = place(world, actor)
    source.stackable, source.quantity, source.sourceId = True, 1, "issued-source"
    target = source.model_copy(
        deep=True, update={"id": "receiving-stack", "carrierId": actor.id}
    )
    world.server.item_service.add_item(target)
    if incompatible == "provenance":
        target.sourceId = "another-source"
    else:
        child = place(world, actor)
        child.parentItemId = source.id
        world.server.item_service.add_item(child)
    world.server.max_carried_items = 1
    before = source.model_copy(deep=True)
    assert await move(ctx, source, "actor_inventory")
    assert source == before
    assert target.quantity == 1


@pytest.mark.parametrize(
    "failure",
    [
        "full",
        "cycle",
        "foreign",
        "ancestor",
        "lock",
        "placement",
        "offline",
        "held_by_other",
    ],
)
async def test_refused_moves_leave_source_and_contents_intact(world, failure):
    actor, machine, ctx = setup(world)
    source = place(world, actor)
    args = {}
    destination = "actor_inventory"
    if failure == "full":
        world.server.max_carried_items = 0
    elif failure == "cycle":
        destination, args = "container", {"target": source.id}
    elif failure == "foreign":
        ctx.rule = {
            "authorId": world.join("Other", permissions={"item.edit.own"}).user_id
        }
    elif failure == "ancestor":
        other = world.join("Other")
        container = place(world, other)
        source.parentItemId = container.id
        world.server.item_service.add_item(source)
    elif failure == "lock":
        source.carrierId = actor.id
        source.protection = ItemProtection(
            authorityId="issuer", authorityName="Issuer", handDrop=True
        )
        destination = "actor_square"
    elif failure == "placement":
        actor.z = 4000
        destination = "actor_square"
    elif failure == "held_by_other":
        source.carrierId = world.join("Other").id
    else:
        world.server.clients.pop(actor.websocket)
    before = source.model_copy(deep=True)
    assert await move(ctx, source, destination, **args)
    assert source == before
    assert world.server.item_service.find_item(source.id) is source


async def test_selected_user_receives_same_id_and_stale_selection_is_refused(world):
    actor, machine, ctx = setup(world)
    recipient = world.join(
        "Recipient", permissions={"item.pickup_drop.any", "item.use"}
    )
    source = place(world, actor)
    source.carrierId = actor.id
    ctx.selection = RuleSelection(
        "user", recipient.id, {"choices_from": "online_users"}
    )
    assert await move(ctx, source, "selected_inventory") is None
    assert source.carrierId == recipient.id
    second = place(world, actor)
    world.server.clients.pop(recipient.websocket)
    assert await move(ctx, second, "selected_inventory")
    assert second.carrierId is None


async def test_physical_transition_events_fire_once_and_containment_has_no_physical_events(
    world,
):
    actor, machine, ctx = setup(world)
    source = place(
        world,
        actor,
        rules=[
            rule([say("picked", "actor")], when="picked_up", rule_id="pickup"),
            rule([say("dropped", "actor")], when="dropped", rule_id="drop"),
        ],
    )
    world.transport.clear()
    assert await move(ctx, source, "actor_inventory") is None
    await world.server.item_runtime.rules.settle()
    assert chat(world, actor) == ["picked"]
    assert await move(ctx, source, "actor_square") is None
    await world.server.item_runtime.rules.settle()
    assert chat(world, actor) == ["picked", "dropped"]

    assert await move(ctx, source, "container", target=machine.id) is None
    assert await move(ctx, source, "actor_inventory") is None
    await world.server.item_runtime.rules.settle()
    assert chat(world, actor) == ["picked", "dropped"]


async def test_selected_recipient_is_the_pickup_actor_and_handing_has_one_event(world):
    actor, machine, ctx = setup(world)
    receiver = world.join("Recipient", permissions={"item.pickup_drop.any", "item.use"})
    source = place(
        world,
        actor,
        rules=[
            rule(
                [say("picked by {actor}", "actor")], when="picked_up", rule_id="pickup"
            ),
            rule(
                [say("handed to {recipient}", "actor")], when="handed", rule_id="hand"
            ),
        ],
    )
    ctx.selection = RuleSelection("user", receiver.id, {"choices_from": "online_users"})
    world.transport.clear()
    assert await move(ctx, source, "selected_inventory") is None
    await world.server.item_runtime.rules.settle()
    assert chat(world, receiver) == ["picked by Recipient"]
    assert chat(world, actor) == []
    source.carrierId = actor.id
    world.transport.clear()
    assert await move(ctx, source, "selected_inventory") is None
    await world.server.item_runtime.rules.settle()
    assert chat(world, actor) == ["handed to Recipient"]
    assert chat(world, receiver) == []


async def test_actorless_fixed_moves_can_relocate_and_contain_but_not_take_inventory(
    world,
):
    actor, machine, ctx = setup(world)
    ctx.actor = None
    source = place(world, actor)
    machine.x += 2
    assert await move(ctx, source, "item_square") is None
    assert source.x == machine.x
    assert await move(ctx, source, "container", target=machine.id) is None
    assert source.parentItemId == machine.id
    assert await move(ctx, source, "actor_inventory")
    assert source.parentItemId == machine.id


@pytest.mark.parametrize("destination", ["actor_square", "selected_inventory"])
async def test_teleporting_actor_or_recipient_is_not_a_move_destination(
    world, monkeypatch, destination
):
    actor, machine, ctx = setup(world)
    source = place(world, actor)
    receiver = world.join("Recipient", permissions={"item.pickup_drop.any", "item.use"})
    ctx.selection = RuleSelection("user", receiver.id, {"choices_from": "online_users"})
    moving = actor if destination == "actor_square" else receiver
    monkeypatch.setattr(
        world.server.item_runtime, "is_teleporting", lambda client: client is moving
    )
    assert await move(ctx, source, destination)
    assert source.carrierId is None and source.parentItemId is None


async def test_author_permissions_are_rechecked_before_commit(world, monkeypatch):
    actor, machine, ctx = setup(world)
    source = place(world, actor)
    apply = world.server.item_runtime.inventory.apply

    async def revoke(plan):
        actor.permissions.clear()
        return await apply(plan)

    monkeypatch.setattr(world.server.item_runtime.inventory, "apply", revoke)
    assert await move(ctx, source, "actor_inventory")
    assert source.carrierId is None
