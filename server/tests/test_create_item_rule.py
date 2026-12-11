"""The Create item rule action: issuing independent copies of a world item."""

from __future__ import annotations

from app.auth_service import DEFAULT_ROLE_PERMISSIONS
from app.item_protection import set_lock
from app.protocol_models.audio import WorldSoundPacket
from app.world_readouts import _world_issues

from .conftest import World
from .test_item_rules import chat, place, rule, say, use

USER = DEFAULT_ROLE_PERMISSIONS["user"]


def create(source, quantity=1, destination="inventory") -> dict:
    return {
        "kind": "create_item",
        "args": {"source": source.id, "quantity": quantity, "destination": destination},
    }


def setup(world: World, quantity=2, destination="inventory", after=()):
    """An issuer's locked ticket and a dispenser whose Used rule creates copies of it."""
    issuer = world.join("Issuer", x=3, y=3)
    ticket = place(world, issuer, title="Ticket")
    ticket.title = "Ticket"
    set_lock(ticket, "lockDuplicate", True, (str(issuer.user_id), "Issuer"))
    dispenser = place(
        world,
        issuer,
        rules=[
            rule([create(ticket, quantity, destination), *after], author=issuer.user_id)
        ],
    )
    dispenser.x, dispenser.y = 10, 10
    return issuer, ticket, dispenser


def held(world: World, client):
    return world.server.item_service.find_carried_items(client.id)


def assert_acquisitions(world: World, recipient, count: int) -> None:
    """Check one world pickup cue per committed inventory acquisition."""
    cues = [
        packet
        for packet in world.transport.packets_of_type(recipient, WorldSoundPacket)
        if packet.sound == "/sounds/item_pickup.ogg"
    ]
    assert len(cues) == count
    for cue in cues:
        assert cue.actorId == recipient.id and cue.localFeedback is True
        assert (cue.x, cue.y, cue.z) == (
            recipient.x,
            recipient.y,
            recipient.z,
        )


async def test_issued_copies_belong_to_the_player_and_overflow_to_their_feet(
    make_world, tmp_path
):
    path = tmp_path / "items.json"
    world = make_world(state_file=path)
    world.server.max_carried_items = 3
    issuer, ticket, dispenser = setup(world, quantity=2, after=[say("Enjoy.", "actor")])
    player = world.join("Player", permissions=USER, x=10, y=10)
    listener = world.join("Listener", x=11, y=10)

    await use(world, player, dispenser)
    copies = held(world, player)
    assert len(copies) == 2 and "You received 2 Ticket." in chat(world, player)
    assert_acquisitions(world, player, 1)
    nearby_cues = [
        packet
        for packet in world.transport.packets_of_type(listener, WorldSoundPacket)
        if packet.sound == "/sounds/item_pickup.ogg"
    ]
    assert len(nearby_cues) == 1
    assert nearby_cues[0].actorId == player.id
    for copy in copies:
        assert copy.id != ticket.id and copy.createdBy == player.user_id
        assert copy.sourceId == ticket.id and copy.title == "Ticket"
        assert copy.protection == ticket.protection
    assert "Enjoy." in chat(world, player)

    # Later copies follow the source's edits; earlier ones keep theirs.
    ticket.title = "Gold ticket"
    await use(world, player, dispenser)
    assert len(held(world, player)) == 3
    feet = [
        i
        for i in world.server.item_service.items.values()
        if i.sourceId == ticket.id and i.carrierId is None
    ]
    assert [(i.title, i.x, i.y) for i in feet] == [("Gold ticket", 10, 10)]
    assert chat(world, player)[-2] == (
        "You received 2 Gold ticket. Your hands are full, so 1 was set down at your feet."
    )
    assert sorted(c.title for c in held(world, player)) == [
        "Gold ticket",
        "Ticket",
        "Ticket",
    ]
    assert_acquisitions(world, player, 2)

    # A successful operation that only sets items down has no inventory cue.
    await use(world, player, dispenser)
    assert len(held(world, player)) == 3
    assert_acquisitions(world, player, 2)

    # Provenance survives a restart; a missing source is a World issue and issues
    # nothing, while existing copies stay.
    world.server.item_service.save_state()
    restored = make_world(state_file=path).server.item_service.items
    assert restored[feet[0].id].sourceId == ticket.id
    world.server.item_service.remove_item(ticket.id)
    assert any(
        "Create item has no source item" in i for i in _world_issues(world.server)
    )
    before = len(world.server.item_service.items)
    await use(world, player, dispenser)
    assert chat(world, player)[-1] == (
        "Nothing was created: the source item no longer exists."
    )
    assert len(world.server.item_service.items) == before
    assert_acquisitions(world, player, 2)


async def test_refusals_create_nothing_and_stop_the_rule(make_world):
    world = make_world(max_items_per_user=3)
    issuer, ticket, dispenser = setup(world, quantity=3, after=[say("Enjoy.", "actor")])
    player = world.join("Player", permissions=USER, x=10, y=10)
    items = world.server.item_service.items
    # An author who doesn't administer items.
    issuer.permissions.discard("item.edit.any")

    # The player already owns one item: three more would pass the limit.
    place(world, player)
    count = len(items)
    await use(world, player, dispenser)
    assert len(items) == count
    assert chat(world, player)[-1] == (
        "Nothing was created: the recipient would own more than 3 items."
    )

    # The author must own the source, and still be allowed to create items.
    other = world.join("Other", permissions=USER)
    ticket.createdBy = other.user_id
    dispenser.params["rules"][0]["actions"][0]["args"]["quantity"] = 1
    await use(world, player, dispenser)
    assert chat(world, player)[-1].endswith(
        "the rule's author does not own the source item."
    )
    ticket.createdBy = issuer.user_id
    issuer.permissions.discard("item.create")
    await use(world, player, dispenser)
    assert chat(world, player)[-1].endswith("the rule's author may not create items.")
    issuer.permissions.add("item.create")

    # The source's duplicate lock binds an author who isn't its authority.
    set_lock(ticket, "lockDuplicate", True, (other.user_id, "Other"))
    ticket.protection = ticket.protection.model_copy(
        update={"authorityId": other.user_id}
    )
    issuer.permissions.discard("item.edit.any")
    await use(world, player, dispenser)
    assert chat(world, player)[-1].endswith(
        "the source item is protected from duplication."
    )
    assert len(items) == count and "Enjoy." not in chat(world, player)
    assert_acquisitions(world, player, 0)


async def test_held_sources_squares_and_nested_issuers(world: World):
    issuer, ticket, dispenser = setup(world, quantity=1, destination="item_square")
    player = world.join("Player", permissions=USER, x=10, y=10)
    # The source may be carried by someone else.
    ticket.carrierId = issuer.id
    await use(world, player, dispenser)
    made = [
        i for i in world.server.item_service.items.values() if i.sourceId == ticket.id
    ]
    assert [(i.x, i.y, i.carrierId) for i in made] == [(10, 10, None)]
    assert_acquisitions(world, player, 0)

    # An issued dispenser keeps its rule's author, so the copy issues tickets too.
    machine = place(
        world,
        issuer,
        rules=[rule([create(dispenser, 1)], author=issuer.user_id)],
    )
    machine.x, machine.y = 10, 10
    await use(world, player, machine)
    copy = next(i for i in held(world, player) if i.sourceId == dispenser.id)
    assert copy.params["rules"][0]["authorId"] == issuer.user_id
    await use(world, player, copy)
    assert (
        len(
            [
                i
                for i in world.server.item_service.items.values()
                if i.sourceId == ticket.id
            ]
        )
        == 2
    )


async def test_existing_create_reference_survives_containment(world: World):
    _, ticket, dispenser = setup(world, quantity=1)
    service = world.server.item_service
    source = ticket.model_copy(update={"parentItemId": dispenser.id})
    service.add_item(source)
    player = world.join("Player", permissions=USER, x=10, y=10)

    await use(world, player, dispenser)

    (issued,) = held(world, player)
    assert issued.sourceId == ticket.id and issued.title == ticket.title
    assert issued.parentItemId is None
    assert service.find_item(ticket.id) is source
    assert ticket.id not in service.items


async def test_an_unplaceable_square_creates_nothing(make_world):
    world = make_world(grid_size=41)
    issuer, ticket, dispenser = setup(world, quantity=2, destination="item_square")
    player = world.join("Player", permissions=USER, x=10, y=10)
    # A ticket 35 squares wide fits where it is, but not from the dispenser's square.
    ticket.endX = ticket.x + 34
    count = len(world.server.item_service.items)
    await use(world, player, dispenser)
    assert chat(world, player)[-1] == (
        "Nothing was created: the item footprint does not fit at this position."
    )
    assert len(world.server.item_service.items) == count


async def test_an_item_held_by_an_offline_player_can_still_be_copied(world: World):
    issuer, ticket, dispenser = setup(world, quantity=1)
    ticket.carrierId = issuer.id
    world.server.item_service.stow_carried_items(issuer)
    assert ticket.id not in world.server.item_service.items
    player = world.join("Player", permissions=USER, x=10, y=10)

    await use(world, player, dispenser)
    copies = held(world, player)
    assert [c.sourceId for c in copies] == [ticket.id]
    assert "You received Ticket." in chat(world, player)
    assert not any("no source item" in issue for issue in _world_issues(world.server))
