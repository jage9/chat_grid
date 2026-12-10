"""Recursive copies retain independent contents, stock and type-owned resources."""

from app.auth_service import DEFAULT_ROLE_PERMISSIONS
from app.inventory import InventoryPlan, KEEP_RULE_AUTHORS, STALE
from app.item_protection import set_lock
from app.items.types.piano.songs import PIANO_SONGS

from .test_create_item_rule import create, held
from .test_exchange_rule import shop, tickets, sodas
from .test_item_duplicate import duplicate
from .test_item_rules import chat, place, rule, use

USER = DEFAULT_ROLE_PERMISSIONS["user"]


def machine(world):
    """An authored machine with a nested finite ticket source and external source."""
    owner = world.join("Owner", x=3, y=3)
    root = place(world, owner, title="Machine")
    box = place(world, owner, title="Inner box")
    ticket = place(world, owner, title="Ticket")
    external = place(world, owner, title="External")
    box.parentItemId = root.id
    ticket.parentItemId = box.id
    ticket.stock, ticket.quantity, ticket.stackable = 4, 7, True
    ticket.ruleState = {"vars": {"used": 99}}
    service = world.server.item_service
    service.add_item(box)
    service.add_item(ticket)
    root.params["rules"] = [
        rule([create(ticket, 2), create(external, 1)], author=owner.user_id)
    ]
    return owner, root, box, ticket, external


async def test_duplicate_remaps_nested_sources_and_issues_independent_stock(world):
    owner, root, box, ticket, external = machine(world)
    copier = world.join("Copier", x=12, y=9)
    result = await duplicate(world, copier, root)
    assert result.ok, result.message
    service = world.server.item_service
    copy = service.items[result.itemId]
    [copied_box] = service.children(copy.id)
    [copied_ticket] = service.children(copied_box.id)
    assert {copy.id, copied_box.id, copied_ticket.id}.isdisjoint(
        {root.id, box.id, ticket.id}
    )
    assert all(
        item.createdBy == copier.user_id for item in (copy, copied_box, copied_ticket)
    )
    assert copied_ticket.quantity == 7 and copied_ticket.stock == 4
    assert copied_ticket.ruleState == {}
    assert all(item.sourceId is None for item in (copy, copied_box, copied_ticket))
    actions = copy.params["rules"][0]["actions"]
    assert actions[0]["args"]["source"] == copied_ticket.id
    assert actions[1]["args"]["source"] == external.id
    assert copy.params["rules"][0]["authorId"] == copier.user_id
    await use(world, copier, copy)
    assert copied_ticket.stock == 2 and ticket.stock == 4
    rewards = [
        item for item in held(world, copier) if item.sourceId == copied_ticket.id
    ]
    assert len(rewards) == 1 and rewards[0].quantity == 2
    assert ticket.quantity == 7


async def test_rule_create_copies_every_child_with_genuine_provenance(world):
    owner, root, box, ticket, _ = machine(world)
    root.stackable = True
    dispenser = place(
        world, owner, rules=[rule([create(root, 2)], author=owner.user_id)]
    )
    dispenser.x, dispenser.y = 10, 10
    player = world.join("Player", permissions=USER, x=10, y=10)
    await use(world, player, dispenser)
    roots = [item for item in held(world, player) if item.sourceId == root.id]
    assert len(roots) == 2
    child_ids = set()
    service = world.server.item_service
    for issued in roots:
        [inner] = service.children(issued.id)
        [source] = service.children(inner.id)
        child_ids.update((inner.id, source.id))
        assert inner.sourceId == box.id and source.sourceId == ticket.id
        assert source.stock == 4 and source.createdBy == player.user_id
        assert issued.params["rules"][0]["actions"][0]["args"]["source"] == source.id
        assert issued.params["rules"][0]["authorId"] == owner.user_id
    assert len(child_ids) == 4


async def test_issued_machine_keeps_nonadmin_rule_author_authority_over_copied_sources(
    world,
):
    owner, root, original_box, original_ticket, _ = machine(world)
    owner.permissions = USER | {"item.rules"}
    dispenser = place(world, owner, rules=[rule([create(root)], author=owner.user_id)])
    dispenser.x, dispenser.y = 10, 10
    player = world.join("Player", permissions=USER, x=10, y=10)
    await use(world, player, dispenser)
    [issued] = [item for item in held(world, player) if item.sourceId == root.id]
    service = world.server.item_service
    [inner] = service.children(issued.id)
    [copied_ticket] = service.children(inner.id)
    for original in (original_ticket, original_box, root):
        service.remove_item(original.id)
    await use(world, player, issued)
    assert copied_ticket.stock == 2
    assert original_ticket.stock == 4
    [reward] = [
        item for item in held(world, player) if item.sourceId == copied_ticket.id
    ]
    assert reward.quantity == 2


async def test_external_rules_cannot_use_a_copied_subtrees_issuer_authority(world):
    owner, root, _, _, _ = machine(world)
    owner.permissions = USER | {"item.rules"}
    dispenser = place(world, owner, rules=[rule([create(root)], author=owner.user_id)])
    dispenser.x, dispenser.y = 10, 10
    player = world.join("Player", permissions=USER, x=10, y=10)
    await use(world, player, dispenser)
    [issued] = held(world, player)
    service = world.server.item_service
    [inner] = service.children(issued.id)
    [source] = service.children(inner.id)
    external = place(world, owner, rules=[rule([create(source)], author=owner.user_id)])
    external.x, external.y = 10, 10
    await use(world, player, external)
    assert "does not own" in chat(world, player)[-1]
    assert source.stock == 4 and held(world, player) == [issued]
    # Detaching the source also removes the internal origin's scoped grant.
    assert await world.server.item_runtime.inventory.move(player, source) is None
    await use(world, player, issued)
    assert "does not own" in chat(world, player)[-1]
    assert source.stock == 4


async def test_repeated_issuance_preserves_only_valid_scoped_authority(world):
    owner, root, _, _, _ = machine(world)
    owner.permissions = USER | {"item.rules"}
    dispenser = place(world, owner, rules=[rule([create(root)], author=owner.user_id)])
    dispenser.x, dispenser.y = 10, 10
    player = world.join("Player", permissions=USER, x=10, y=10)
    await use(world, player, dispenser)
    [issued] = held(world, player)
    inventory = world.server.item_runtime.inventory
    plan = InventoryPlan()
    repeated, _ = inventory.plan_copy(
        plan,
        issued,
        player,
        (10, 10, 0),
        rule_author=KEEP_RULE_AUTHORS,
        carried=True,
        author_id=owner.user_id,
        require_ownership=True,
        issued=True,
        origin=issued,
    )
    assert await inventory.apply(plan) is None
    service = world.server.item_service
    [inner] = service.children(repeated.id)
    [source] = service.children(inner.id)
    assert source.copyAuthority.authorId == owner.user_id
    assert source.copyAuthority.rootId == repeated.id
    await use(world, player, repeated)
    assert source.stock == 2


async def test_copy_authority_persists_offline_without_entering_the_wire(world):
    owner, root, _, _, _ = machine(world)
    owner.permissions = USER | {"item.rules"}
    dispenser = place(world, owner, rules=[rule([create(root)], author=owner.user_id)])
    dispenser.x, dispenser.y = 10, 10
    player = world.join("Player", permissions=USER, x=10, y=10)
    await use(world, player, dispenser)
    [issued] = held(world, player)
    service = world.server.item_service
    [inner] = service.children(issued.id)
    [source] = service.children(inner.id)
    grant = source.copyAuthority.model_copy()
    assert "copyAuthority" not in source.model_dump()
    state = service.dump_state()
    service.restore_state(state)
    reloaded = service.find_item(source.id)
    assert reloaded.copyAuthority == grant
    restored_root = service.find_item(issued.id)
    assert restored_root.copyAuthority.rootId == issued.id
    service.unstow_items(player)
    await use(world, player, restored_root)
    assert reloaded.stock == 2


async def test_exchange_issues_the_whole_product_subtree_with_one_payment(world):
    owner, player, product, payment, shop_item = shop(world)
    service = world.server.item_service
    source = service.default_item(owner, "widget")
    source.parentItemId = product.id
    source.stock = 2
    service.add_item(source)
    product.params["rules"] = [rule([create(source)], author=owner.user_id)]
    await use(world, player, shop_item)
    [bought] = sodas(world, product)
    [copied_source] = service.children(bought.id)
    assert tickets(world, payment) == 2
    assert copied_source.sourceId == source.id
    assert copied_source.stock == 2 and copied_source.createdBy == player.user_id
    assert bought.params["rules"][0]["actions"][0]["args"]["source"] == copied_source.id


async def test_copied_descendant_recordings_are_independent_and_keep_authored_settings(
    world,
):
    owner, root, _, _, _ = machine(world)
    service = world.server.item_service
    source = service.default_item(owner, "piano")
    source.parentItemId = root.id
    source.params.update(songId="original", instrument="organ")
    service.add_item(source)
    songs = service.dataset(PIANO_SONGS).songs
    songs["original"] = {"notes": [{"midi": 60}]}
    copier = world.join("Copier")
    result = await duplicate(world, copier, root)
    assert result.ok
    copied = next(
        item for item in service.children(result.itemId) if item.type == "piano"
    )
    assert copied.params["instrument"] == "organ"
    copied_song = copied.params["songId"]
    assert copied_song != "original"
    assert songs[copied_song] == songs["original"]
    songs[copied_song]["notes"][0]["midi"] = 72
    assert songs["original"]["notes"][0]["midi"] == 60


async def test_foreign_or_protected_descendant_refuses_the_whole_copy(world):
    owner, root, _, ticket, _ = machine(world)
    copier = world.join("Copier", permissions=USER | {"item.rules"})
    before = {item.id for item in world.server.item_service.all_items()}
    result = await duplicate(world, copier, root)
    assert not result.ok
    assert {item.id for item in world.server.item_service.all_items()} == before
    copier.permissions.add("item.edit.any")
    set_lock(ticket, "lockDuplicate", True, (owner.user_id, "Owner"))
    # The owner can copy its own protected descendants. A different author with
    # their ownership but without administrative override cannot bypass the lock.
    copier.permissions.discard("item.edit.any")
    for item in world.server.item_service.all_items():
        if item.id != root.id:
            item.createdBy = copier.user_id
    result = await duplicate(world, copier, root)
    assert not result.ok and "protect" in result.message.lower()
    assert {item.id for item in world.server.item_service.all_items()} == before


async def test_quota_counts_every_descendant_and_copies_nothing(world):
    _, root, _, _, _ = machine(world)
    copier = world.join("Copier")
    world.server.max_items_per_user = 2
    before = {item.id for item in world.server.item_service.all_items()}
    result = await duplicate(world, copier, root)
    assert not result.ok and "limit" in result.message.lower()
    assert {item.id for item in world.server.item_service.all_items()} == before


async def test_resource_failure_rolls_back_all_descendants_and_recordings(world):
    owner, root, _, _, _ = machine(world)
    service = world.server.item_service
    songs = service.dataset(PIANO_SONGS)
    songs.songs["original"] = {"notes": [{"midi": 60}]}
    for _ in range(2):
        piano = service.default_item(owner, "piano")
        piano.parentItemId = root.id
        piano.params["songId"] = "original"
        service.add_item(piano)
    copier = world.join("Copier")
    save = songs.save
    saves = 0

    def fail_second():
        nonlocal saves
        saves += 1
        return saves != 2 and save()

    songs.save = fail_second
    before = {item.id for item in service.all_items()}
    result = await duplicate(world, copier, root)
    assert not result.ok and "recording" in result.message
    assert {item.id for item in service.all_items()} == before
    assert set(songs.songs) == {"original"}


async def test_planned_copy_rechecks_new_children_and_descendant_stock(world):
    owner, root, _, ticket, _ = machine(world)
    inventory = world.server.item_runtime.inventory
    plan = InventoryPlan()
    inventory.plan_copy(plan, root, owner, (5, 5, 0), rule_author=KEEP_RULE_AUTHORS)
    ticket.stock = 3
    assert await inventory.apply(plan) == STALE
    plan = InventoryPlan()
    inventory.plan_copy(plan, root, owner, (5, 5, 0), rule_author=KEEP_RULE_AUTHORS)
    added = world.server.item_service.default_item(owner, "widget")
    added.parentItemId = root.id
    world.server.item_service.add_item(added)
    assert await inventory.apply(plan) == STALE
