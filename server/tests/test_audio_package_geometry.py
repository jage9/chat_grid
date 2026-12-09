"""Package geometry supplies placement for both continuous and issued audio."""

from dataclasses import replace

from app.acoustics import AcousticPoint
from app.item_type_handlers import ITEM_TYPE_HANDLERS
from app.protocol_models.audio import ItemUseSoundPacket
from app.world_audio_sources import item_audio_source, item_source_id


async def test_non_elevator_levels_locate_continuous_and_item_use_audio(
    world, monkeypatch
):
    listener = world.join("Listener", x=9, y=5, z=38)
    item = world.server.item_service.default_item(listener, "widget")
    item.x, item.y, item.z = 2, 3, 0
    item.endX, item.endY, item.endZ = 7, 6, 4
    item.params.update(
        levels=[0, 40], floorZs=[999], emitSound="/sounds/test.ogg", emitRange=20
    )
    monkeypatch.setitem(
        ITEM_TYPE_HANDLERS,
        "widget",
        replace(
            ITEM_TYPE_HANDLERS["widget"],
            occupied_elevations=lambda record: tuple(record.params["levels"]),
        ),
    )
    world.server.item_service.add_item(item)
    continuous = world.server.world_acoustics.project(listener, object())
    plan = next(
        plan for plan in continuous.upserts if plan.id == item_source_id(item.id)
    )
    assert (plan.x, plan.y, plan.z) == (7, 5, 40)
    await world.server.delivery.send(
        listener,
        ItemUseSoundPacket(
            type="item_use_sound",
            itemId=item.id,
            sound="/sounds/test.ogg",
            x=item.x,
            y=item.y,
            z=item.z,
            acousticZoneId="floor:0",
            range=20,
        ),
    )
    event = world.transport.last_packet_of_type(listener, ItemUseSoundPacket)
    assert event.acousticAdmission == "accepted"
    assert (event.acousticPlan.x, event.acousticPlan.y, event.acousticPlan.z) == (
        7,
        5,
        40,
    )


def test_ordinary_item_does_not_interpret_an_unowned_floor_parameter(world):
    actor = world.join("Author")
    item = world.server.item_service.default_item(actor, "widget")
    item.x, item.y, item.z, item.endZ = 2, 3, 0, 4
    item.params["floorZs"] = [999]
    position = item_audio_source(item).point(AcousticPoint(2, 3, 2, "floor:2"))
    assert (position.x, position.y, position.z) == (2, 3, 2)


def test_package_served_floor_order_breaks_audio_ties(world, monkeypatch):
    actor = world.join("Author")
    monkeypatch.setitem(
        ITEM_TYPE_HANDLERS,
        "radio_station",
        replace(
            ITEM_TYPE_HANDLERS["radio_station"], occupied_elevations=lambda _: (40, 0)
        ),
    )
    item = world.server.item_service.default_item(actor, "radio_station")
    position = item_audio_source(item).point(
        AcousticPoint(item.x, item.y, 20, "floor:20")
    )
    assert position.z == 40
