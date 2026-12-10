"""The shared inventory service: planned, all-or-nothing creation and consumption."""

from __future__ import annotations

from app.auth_service import DEFAULT_ROLE_PERMISSIONS
from app.inventory import STALE, InventoryPlan
from app.items.types.piano.songs import PIANO_SONGS

from .conftest import World
from .test_consume_item_rule import consume, gate, setup
from .test_create_item_rule import create, held
from .test_item_rules import chat, place, rule, say, use

USER = DEFAULT_ROLE_PERMISSIONS["user"]


def piano_dispenser(world: World, quantity: int):
    """An issuer's piano with a recording, and a dispenser that creates copies of it."""
    issuer = world.join("Issuer", x=3, y=3)
    service = world.server.item_service
    piano = service.default_item(issuer, "piano")
    piano.params["songId"] = "tune"
    service.dataset(PIANO_SONGS).songs["tune"] = {"notes": [{"midi": 60}]}
    service.add_item(piano)
    dispenser = place(
        world,
        issuer,
        rules=[
            rule(
                [create(piano, quantity), say("Enjoy.", "actor")], author=issuer.user_id
            )
        ],
    )
    dispenser.x, dispenser.y = 10, 10
    return piano, dispenser


async def test_a_copy_that_fails_mid_batch_creates_nothing_and_keeps_no_recordings(
    world: World,
):
    piano, dispenser = piano_dispenser(world, quantity=3)
    player = world.join("Player", permissions=USER, x=10, y=10)
    recordings = world.server.item_runtime.runtimes["piano"].recordings  # type: ignore[attr-defined]
    saves = 0
    save = recordings.save

    def second_save_fails() -> bool:
        nonlocal saves
        saves += 1
        return saves != 2 and save()

    recordings.save = second_save_fails
    before = set(world.server.item_service.items)

    await use(world, player, dispenser)

    assert set(world.server.item_service.items) == before
    assert set(recordings.songs) == {"tune"}
    assert chat(world, player)[-1] == (
        "Nothing was created: Could not save the copied recording. Please try again."
    )
    assert "Enjoy." not in chat(world, player)


async def test_an_item_that_cannot_be_carried_is_set_down_instead(
    world: World, monkeypatch
):
    piano, dispenser = piano_dispenser(world, quantity=1)
    service = world.server.item_service
    default_item = service.default_item

    def fixed_in_place(owner, item_type):
        item = default_item(owner, item_type)
        item.capabilities = [c for c in item.capabilities if c != "carryable"]
        return item

    monkeypatch.setattr(service, "default_item", fixed_in_place)
    player = world.join("Player", permissions=USER, x=10, y=10)

    await use(world, player, dispenser)

    assert held(world, player) == []
    (copy,) = [
        i for i in world.server.item_service.items.values() if i.sourceId == piano.id
    ]
    assert (copy.x, copy.y, copy.carrierId) == (10, 10, None)
    assert (
        "You received piano. It can't be carried, so it was set down at your feet."
        in chat(world, player)
    )


async def test_overlapping_takes_never_spend_the_same_units(world: World):
    issuer, player, source, stacks, _ = setup(world)
    # Two tolls each want 3 of the player's 5 tickets, fired together.
    tolls = [gate(world, issuer, consume(3, source=source.id)) for _ in range(2)]
    engine = world.server.item_runtime.rules
    for toll in tolls:
        engine.fire("used", toll, player)
    await engine.settle()

    left = [i for i in stacks if i.id in world.server.item_service.items]
    assert sum(i.quantity for i in left) == 2
    refusals = [line for line in chat(world, player) if line.startswith("Nothing")]
    assert refusals == ["Nothing was taken: this needs 3, and you have 2."]


async def test_a_plan_changes_nothing_when_its_items_changed_first(world: World):
    issuer, player, source, (small, large), _ = setup(world)
    inventory = world.server.item_runtime.inventory
    plan = InventoryPlan()
    assert (
        inventory.plan_take(
            plan, player, issuer.user_id, {"match": "source", "source": source.id}, 4
        )
        is None
    )
    large.quantity = 1  # spent elsewhere after planning

    assert await inventory.apply(plan) == STALE
    assert (small.quantity, large.quantity) == (2, 1)
    assert small.id in world.server.item_service.items


async def test_payment_frees_the_slot_a_delivery_uses(world: World):
    world.server.max_carried_items = 3
    issuer, player, source, (small, large), fake = setup(world)
    product = place(world, issuer)
    product.title = "Soda"
    inventory = world.server.item_runtime.inventory
    plan = InventoryPlan()
    paid = {"match": "source", "source": source.id}
    assert inventory.plan_take(plan, player, issuer.user_id, paid, 2) is None
    assert (
        inventory.plan_issue(
            plan, product.id, player, issuer.user_id, "inventory", 1, product
        )
        is None
    )
    # Planning changed nothing yet.
    assert small.id in world.server.item_service.items

    assert await inventory.apply(plan, notify=player) is None
    titles = sorted(i.title for i in held(world, player))
    assert (
        titles == ["Soda", "Ticket", "widget"]
        and small.id not in world.server.item_service.items
    )
    assert chat(world, player)[-1] == "You received Soda."
