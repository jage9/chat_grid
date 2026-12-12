"""Opening-time world descriptions and targeted arrival use the same client fixture."""

import json
from pathlib import Path

from .conftest import make_teleporter

from app.models import (
    AmbianceRegion,
    BroadcastPositionPacket,
    InclineAuthoringResultPacket,
    ItemActionsResultPacket,
    LocationArrivalPacket,
    ItemUpsertPacket,
    NamedRegion,
    PlatformActionResultPacket,
    WallDoor,
    WorldReadoutResultPacket,
)
from app.builder_authoring import revision
from app.protocol_models.context_actions import ContextActionResultPacket
from app.world_readouts import project_arrival
from .conftest import make_elevator

FIXTURE = json.loads(
    (
        Path(__file__).parents[2] / "client/src/state/fixtures/worldReadouts.json"
    ).read_text()
)


def setup_world(make_world):
    world = make_world(
        structure_presets={"brick": {"title": "Wall", "movementBlocked": True}}
    )
    actor = world.join("Builder", x=1, y=1, client_id="self")
    world.join("Alex", x=2, y=1, client_id="peer")
    for key, name, end in (("studio", "Studio", 10), ("closet", "Closet", 1)):
        world.server.region_service.regions[key] = NamedRegion(
            id=key,
            name=name,
            startZ=0,
            endZ=0,
            startX=0,
            startY=0,
            endX=end,
            endY=end,
        )
    world.server.region_service.restore_state(world.server.region_service.dump_state())
    item = world.server.item_service.default_item(actor, "widget")
    item.id, item.title, item.x, item.y = "box", "Cabinet", 1, 1
    item.endX = 2
    world.server.item_service.add_item(item)
    return world, actor


async def query(world, actor, kind):
    await world.server._handle_message(
        actor,
        json.dumps(
            {
                "type": "world_readout",
                "requestId": "read",
                "kind": kind,
            }
        ),
    )
    return world.transport.last_packet_of_type(actor, WorldReadoutResultPacket)


async def query_issues(world, actor):
    await world.server._handle_message(
        actor,
        json.dumps(
            {
                "type": "context_action",
                "requestId": "issues",
                "targetKind": "builder",
                "targetId": "worldIssues",
                "action": {"id": "builder.world-issues"},
            }
        ),
    )
    return world.transport.last_packet_of_type(actor, ContextActionResultPacket)


async def test_location_and_lists_use_canonical_regions_identity_and_order(make_world):
    world, actor = setup_world(make_world)
    assert (await query(world, actor, "location")).text == FIXTURE["location"]
    for kind in ("users", "items"):
        assert [
            row.model_dump(exclude={"landmark", "actions", "parent"})
            for row in (await query(world, actor, kind)).entries
        ] == FIXTURE[kind]
    # A builder rename is reflected by the next request, without recomputing every player's list.
    world.server.region_service.regions["closet"].name = "Booth"
    assert "Booth, Studio" in (await query(world, actor, "location")).text


async def test_builder_issues_follow_current_platforms_and_permissions(world):
    actor = world.join("Designer", permissions={"world.platform.edit"})
    builder = world.join("Builder")
    await world.server._handle_message(
        builder,
        json.dumps(
            {
                "type": "incline_authoring",
                "action": "create",
                "requestId": "ramp",
                "draft": dict(
                    name="West ramp",
                    startX=3,
                    startY=2,
                    startZ=40,
                    direction="west",
                    length=2,
                    heightChangeTenths=-10,
                ),
            }
        ),
    )
    saved = world.transport.last_packet_of_type(builder, InclineAuthoringResultPacket)
    assert saved.ok and saved.message == "Landing platform missing. See World issues."
    assert (await query_issues(world, actor)).readout.lines == [
        "West ramp, end at 1, 2, 38 needs a platform."
    ]
    world.server.platform_service.mutate(
        None, dict(name="Landing", startX=1, startY=2, endX=1, endY=2, z=38)
    )
    report = await query_issues(world, actor)
    assert report.ok and report.readout.lines == ["No world issues found."]
    actor.permissions = set()
    report = await query_issues(world, actor)
    assert not report.ok and report.readout is None


async def test_unfinished_destinations_and_regions_survive_platform_deletion_and_restore(
    make_world, tmp_path
):
    world = make_world(state_file=tmp_path / "items.json")
    server = world.server
    actor = world.join("Builder")
    platform = server.platform_service.mutate(
        None, dict(name="Landing", startX=4, startY=4, endX=4, endY=4, z=15)
    )
    bounds = dict(startX=4, startY=4, endX=4, endY=4, startZ=15, endZ=15)
    region = NamedRegion(id="roof", name="Roof", **bounds)
    server.region_service.restore_state([region.model_dump()])
    ambiance = AmbianceRegion(id="wind", name="Wind", soundId="city", **bounds)
    server.ambiance_service.ambiances[ambiance.id] = ambiance
    device = make_teleporter(server, actor, "4, 4, 15")
    device.title = "Lift"
    server.item_service.add_item(device)

    await server._handle_message(
        actor,
        json.dumps(
            dict(
                type="platform_delete",
                platformId=platform.id,
                expectedRevision=revision(platform),
            )
        ),
    )
    assert world.transport.last_packet_of_type(actor, PlatformActionResultPacket).ok
    warnings = [
        "Roof, named region: no platform at elevation 15.",
        "Lift, rule 1: teleport to 4, 4, 15. Teleport destination needs a platform.",
    ]
    assert (await query_issues(world, actor)).readout.lines == warnings
    checkpoint = server.world_store.capture("Unfinished roof", actor.id)
    server.platform_service.mutate(
        None, dict(name="Other platform", startX=7, startY=4, endX=7, endY=4, z=15)
    )
    assert (await query_issues(world, actor)).readout.lines == [warnings[1]]
    server.platform_service.mutate(
        None, dict(name="Restored landing", startX=4, startY=4, endX=4, endY=4, z=15)
    )
    assert (await query_issues(world, actor)).readout.lines == [
        "No world issues found."
    ]
    preview = server.world_store.preview(checkpoint["id"])
    server.world_store.restore(checkpoint["id"], preview["worldRevision"], actor.id)
    assert (await query_issues(world, actor)).readout.lines == warnings
    assert server.ambiance_service.ambiances[ambiance.id].startZ == 15


async def test_lists_include_users_and_ground_items_on_other_elevations(world):
    actor = world.join("Actor", x=1, y=1)
    peer = world.join("Upper user", x=1, y=1, z=40)
    world.server.region_service.restore_state(world.server.region_service.dump_state())
    item = world.server.item_service.default_item(actor, "widget")
    item.id, item.title, item.x, item.y, item.z = "upper-box", "Upper cabinet", 1, 1, 40
    world.server.item_service.add_item(item)
    # Listing is discovery, including targets whose platform currently blocks arrivals.
    world.server.platform_service.platforms["second-floor"].teleportable = False
    assert [
        row.model_dump(exclude={"landmark", "actions", "parent"})
        for row in (await query(world, actor, "items")).entries
    ] == FIXTURE["crossElevationItems"]
    peer.x += 1
    assert (await query(world, peer, "users")).entries[0].direction == (
        "40 squares west and below"
    )
    lower = world.server.item_service.default_item(actor, "radio_station")
    lower.x, lower.y = 30, 1
    world.server.item_service.add_item(lower)
    assert [row.id for row in (await query(world, actor, "items")).entries] == [
        lower.id,
        item.id,
    ]
    actor.x, actor.y, actor.z = 88, 0, 420
    lower.title, lower.x, lower.y, lower.z = "Old Timey Radio", 0, 0, 0
    row = next(
        row
        for row in (await query(world, actor, "items")).entries
        if row.id == lower.id
    )
    assert row.description == FIXTURE["westAndBelow"]


async def test_arrival_combines_region_item_and_directional_door_once(
    make_world,
):
    world, actor = setup_world(make_world)
    wall = world.server.structure_service.add_wall(
        actor, preset_id="brick", direction="north"
    )
    wall.doors.append(WallDoor(id="door", title="Studio", offset=0, z=0))
    actor.x, actor.y = 0, 2
    packet = BroadcastPositionPacket(
        type="update_position",
        id=actor.id,
        x=actor.x,
        y=actor.y,
        z=0,
        facingDeg=0,
        acousticZoneId="floor:0",
    )
    assert project_arrival(world.server, actor, packet) is None
    actor.x, actor.y = 1, 1
    packet = packet.model_copy(update={"x": actor.x, "y": actor.y})
    arrival = project_arrival(world.server, actor, packet)
    assert arrival is not None
    assert arrival.model_dump(exclude_none=True) == FIXTURE["arrival"]
    assert project_arrival(world.server, actor, packet) is None
    actor.x = 2
    packet = packet.model_copy(update={"x": 2})
    moved = project_arrival(world.server, actor, packet)
    assert moved is not None and [row.label for row in moved.entries] == ["Alex"]
    assert moved.hasUser
    assert project_arrival(world.server, actor, packet) is None
    actor.x = 1
    packet = packet.model_copy(update={"x": actor.x})
    returned = project_arrival(world.server, actor, packet)
    assert returned is not None
    assert returned.model_dump(exclude_none=True) == {
        **FIXTURE["arrival"],
        "hasItem": False,
        "entries": [
            entry for entry in FIXTURE["arrival"]["entries"] if "navigation" in entry
        ],
    }


async def test_nearby_targets_prioritize_held_items_and_keep_other_cabins_private(
    make_world,
):
    world, actor = setup_world(make_world)
    held = world.server.item_service.default_item(actor, "widget")
    held.id, held.carrierId = "held", actor.id
    world.server.item_service.add_item(held)
    car = make_elevator(world.server, x=actor.x, y=actor.y)
    world.server.elevator_service.elevators["car"] = car.model_copy(
        update={"id": "car"}
    )
    actor.elevator_id = "car"
    await world.server._handle_message(
        actor,
        json.dumps(
            {
                "type": "item_actions",
                "requestId": "nearby",
                "nearby": True,
            }
        ),
    )
    result = world.transport.last_packet_of_type(actor, ItemActionsResultPacket)
    # A rider reaches only what they carry.
    assert result.itemOrder == ["held"]
    assert list(result.items) == ["held"]
    outsider = world.join("Outside", x=1, y=1)
    actor.discovery_position = (0, 1, 0, "elevator:car", None)
    arrival = project_arrival(
        world.server,
        actor,
        BroadcastPositionPacket(
            type="update_position",
            id=actor.id,
            x=1,
            y=1,
            z=0,
            facingDeg=0,
            acousticZoneId="elevator:car",
        ),
    )
    assert arrival is None or outsider.nickname not in [
        row.label for row in arrival.entries
    ]


async def test_delivery_targets_arrival_to_actor_and_keeps_other_motion_cheap(
    make_world,
    monkeypatch,
):
    world, actor = setup_world(make_world)
    observer = world.join("Observer", x=0, y=0)
    place = world.server.incline_service.place
    checked = []

    def checked_place(client):
        checked.append(client.id)
        return place(client)

    monkeypatch.setattr(world.server.incline_service, "place", checked_place)
    actor.discovery_position = (0, 1, 0, "floor:0", None)
    event = BroadcastPositionPacket(
        type="update_position",
        id=actor.id,
        x=1,
        y=1,
        z=0,
        facingDeg=0,
        acousticZoneId="floor:0",
    )
    assert project_arrival(world.server, observer, event) is None
    assert checked == []
    await world.server.delivery.broadcast(event)
    assert len(world.transport.packets_of_type(actor, LocationArrivalPacket)) == 1
    assert world.transport.packets_of_type(observer, LocationArrivalPacket) == []
    assert observer.discovery_position is None


async def test_item_upsert_updates_identity_without_reannouncing_inside_widget(
    make_world,
):
    world, actor = setup_world(make_world)
    actor.discovery_position = (1, 1, 0, "floor:0", None)
    actor.discovery_features = frozenset({"region/studio", "region/closet"})
    item = world.server.items["box"]
    await world.server.delivery.broadcast(
        ItemUpsertPacket(type="item_upsert", item=item)
    )
    assert "item/box" in actor.discovery_features
    actor.x = 2
    packet = BroadcastPositionPacket(
        type="update_position",
        id=actor.id,
        x=2,
        y=1,
        z=0,
        facingDeg=0,
        acousticZoneId="floor:0",
    )
    arrival = project_arrival(world.server, actor, packet)
    assert arrival is not None and [row.label for row in arrival.entries] == ["Alex"]


async def test_held_lists_each_held_item_with_its_stack_and_no_ground_items(
    make_world,
):
    world, actor = setup_world(make_world)
    for key, title, quantity in (("lamp", "Lamp", 1), ("tickets", "Ticket", 5)):
        item = world.server.item_service.default_item(actor, "widget")
        item.id, item.title, item.carrierId = key, title, actor.id
        item.quantity = quantity
        world.server.item_service.add_item(item)
    result = await query(world, actor, "held")
    assert [(e.id, e.label) for e in result.entries] == [
        ("lamp", "Lamp"),
        ("tickets", "Ticket, 5"),
    ]
    assert result.text == "You are holding Lamp and Ticket, 5."
    # Shift+I keeps to unheld items.
    items = await query(world, actor, "items")
    assert [e.id for e in items.entries] == ["box"]
    other = world.join("Empty", x=5, y=5)
    assert (await query(world, other, "held")).entries == []
