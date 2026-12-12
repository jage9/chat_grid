"""Audio channels: authored destinations that survive restarts and checkpoints."""

import json
from pathlib import Path

from app.builder_authoring import revision
from app.channel_service import ChannelService
from app.world_restore import public_world
from app.models import (
    ChannelActionResultPacket,
    ChannelRemovePacket,
    ChannelUpsertPacket,
    NamedRegion,
)


async def send(world, client, **packet):
    await world.server._handle_message(client, json.dumps(packet))
    return world.transport.last_packet_of_type(client, ChannelActionResultPacket)


def fields(world, client) -> dict[str, dict]:
    channel = world.transport.last_packet_of_type(client, ChannelUpsertPacket).channel
    return {row["id"]: row for row in channel.editor.fields}


async def add(world, builder, name="Lobby"):
    added = await send(world, builder, type="channel_add")
    assert added.ok, added.message
    channel = world.server.channel_service.channels[added.channelId]
    renamed = await set_field(world, builder, channel.id, "name", name)
    assert renamed.ok, renamed.message
    return world.server.channel_service.channels[channel.id]


async def set_field(world, builder, channel_id, field, value=None, **extra):
    channel = world.server.channel_service.channels[channel_id]
    return await send(
        world,
        builder,
        type="channel_update",
        channelId=channel_id,
        field=field,
        expectedRevision=revision(channel),
        **({"value": value} if value is not None else {}),
        **extra,
    )


def test_channels_survive_a_restart_with_unique_names(tmp_path: Path):
    service = ChannelService(state_file=tmp_path / "channels.json")
    first, second = service.add(), service.add()
    service.update_properties(first.id, {"volume": 40, "regionOutput": "input region"})
    service.save_state()

    loaded = ChannelService(state_file=service.state_file)

    assert (first.name, second.name) == ("Channel", "Channel 2")
    assert loaded.channels == service.channels
    assert loaded.channels[first.id].volume == 40


async def test_builders_add_edit_and_delete_channels_others_cannot(world):
    outsider = world.join("Outsider", permissions=set())
    refused = await send(world, outsider, type="channel_add")
    assert not refused.ok and world.server.channel_service.channels == {}

    builder = world.join("Builder")
    channel = await add(world, builder)
    assert fields(world, builder)["name"]["value"] == "Lobby"

    turned = await set_field(world, builder, channel.id, "volume", operation="previous")
    assert turned.ok and turned.message == "95"
    stale = await send(
        world,
        builder,
        type="channel_update",
        channelId=channel.id,
        field="volume",
        value=10,
        expectedRevision=revision(channel),
    )
    assert not stale.ok and "changed" in stale.message

    current = world.server.channel_service.channels[channel.id]
    deleted = await send(
        world,
        builder,
        type="channel_delete",
        channelId=channel.id,
        expectedRevision=revision(current),
    )
    assert deleted.ok and world.server.channel_service.channels == {}
    assert world.transport.last_packet_of_type(outsider, ChannelRemovePacket)


async def test_region_output_fields_appear_only_when_they_apply(world):
    builder = world.join("Builder")
    world.server.region_service._store_region(
        NamedRegion(
            id="hall", name="Hall", startX=0, startY=0, endX=5, endY=5, startZ=0, endZ=0
        )
    )
    channel = await add(world, builder)
    assert {"region", "outside"}.isdisjoint(fields(world, builder))

    assert (
        await set_field(world, builder, channel.id, "regionOutput", "named region")
    ).ok
    region = fields(world, builder)["region"]
    assert [option["label"] for option in region["options"]] == ["None", "Hall"]
    assert "outside" not in fields(world, builder)
    assert (await set_field(world, builder, channel.id, "region", "hall")).ok
    refused = await set_field(world, builder, channel.id, "region", "nowhere-real")
    assert not refused.ok

    assert (
        await set_field(world, builder, channel.id, "regionOutput", "input region")
    ).ok
    assert "outside" in fields(world, builder)
    assert "region" not in fields(world, builder)


async def test_checkpoints_and_new_players_carry_channels(world):
    builder = world.join("Builder")
    channel = await add(world, builder)
    dataset = world.server.world_store.datasets["channels"]
    saved = dataset.export()

    world.server.channel_service.remove(channel.id)
    dataset.apply(dataset.normalize(saved))

    assert world.server.channel_service.channels[channel.id].name == "Lobby"
    assert [entry["id"] for entry in public_world(world.server)["channels"]] == [
        channel.id
    ]
