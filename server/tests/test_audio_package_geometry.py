"""Item geometry supplies placement for both continuous and issued audio."""

from app.acoustics import AcousticPoint
from app.protocol_models.audio import ItemUseSoundPacket
from app.world_audio_sources import item_audio_source, item_source_id


async def test_continuous_and_item_use_audio_share_the_nearest_point(world):
    listener = world.join("Listener", x=9, y=5, z=12)
    item = world.server.item_service.default_item(listener, "widget")
    item.x, item.y, item.z = 2, 3, 0
    item.endX, item.endY, item.endZ = 7, 6, 4
    item.params.update(floorZs=[999], emitSound="/sounds/test.ogg", emitRange=20)
    world.server.item_service.add_item(item)
    continuous = world.server.world_acoustics.project(listener, object())
    plan = next(
        plan for plan in continuous.upserts if plan.id == item_source_id(item.id)
    )
    assert (plan.x, plan.y, plan.z) == (7, 5, 4)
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
        4,
    )


def test_ordinary_item_does_not_interpret_an_unowned_floor_parameter(world):
    actor = world.join("Author")
    item = world.server.item_service.default_item(actor, "widget")
    item.x, item.y, item.z, item.endZ = 2, 3, 0, 4
    item.params["floorZs"] = [999]
    position = item_audio_source(item).point(AcousticPoint(2, 3, 2, "floor:2"))
    assert (position.x, position.y, position.z) == (2, 3, 2)
