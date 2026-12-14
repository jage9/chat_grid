"""Audio channel routing: microphones, transmitters and rule sounds to receivers and regions."""

from __future__ import annotations

import asyncio
import json

import pytest

from app import channel_routing
from app.acoustic_zones import client_position_packet
from app.channel_routing import MixerInput, mix, pickup_gain
from app.models import (
    BroadcastChatMessagePacket,
    ItemActionResultPacket,
    ItemUseSoundPacket,
    NamedRegion,
    VoiceAcousticsPacket,
)
from app.protocol_models.audio import ChannelRoutesPacket, ChannelSoundPacket
from app.item_rules.model import validate_rules
from app.world_readouts import _world_issues

PRESETS = {
    "solid": {"title": "Solid", "movementBlocked": True, "soundTransmission": 0},
}


@pytest.fixture
def world(make_world):
    return make_world(
        structure_presets=PRESETS,
        livekit_url="wss://voice.example.test",
        livekit_api_key="test-key",
        livekit_api_secret="test-secret-of-sufficient-length",
    )


async def send(world, actor, packet: dict) -> None:
    await world.server._handle_message(actor, json.dumps(packet))


async def edit(world, actor, item, field, value) -> ItemActionResultPacket:
    await send(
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
    result = world.transport.last_packet_of_type(actor, ItemActionResultPacket)
    await world.server.item_runtime.rules.settle()
    return result


async def use(world, actor, item) -> None:
    world.server.item_runtime.item_last_use_ms.clear()
    await send(world, actor, {"type": "item_use", "itemId": item.id})
    await world.server.item_runtime.rules.settle()


async def switch(world, actor, item, on: bool) -> None:
    result = await edit(world, actor, item, "enabled", on)
    assert result.ok, result.message


async def publish(world, actor) -> None:
    await world.server.delivery.broadcast(client_position_packet(actor))
    await world.server.item_runtime.rules.settle()


async def add_channel(world, builder, name="Lobby", **values) -> str:
    await send(world, builder, {"type": "channel_add"})
    channel = max(world.server.channel_service.channels.values(), key=lambda c: c.name)
    world.server.channel_service.update_properties(channel.id, {"name": name, **values})
    return channel.id


async def place(world, owner, item_type="widget", *, x, y, z=0, **params):
    """Add an item and publish it, as placing one does."""
    item = world.server.item_service.default_item(owner, item_type)
    item.x, item.y, item.z = x, y, z
    item.params.update(params)
    world.server.item_service.add_item(item)
    await world.server.item_runtime.broadcast_item(item)
    return item


def routes(world, client) -> ChannelRoutesPacket:
    """What a client last heard through channels; nothing if never told."""
    sent = world.transport.packets_of_type(client, ChannelRoutesPacket)
    return sent[-1] if sent else ChannelRoutesPacket()


def voices(world, client) -> list[tuple[str | None, float]]:
    return [
        (entry.talkerId, entry.gain)
        for entry in routes(world, client).inputs
        if entry.kind == "voice"
    ]


def media(world, client) -> list[tuple[str | None, float]]:
    return [
        (entry.itemId, entry.gain)
        for entry in routes(world, client).inputs
        if entry.kind == "media"
    ]


def outputs(world, client) -> list[tuple[str | None, str | None, float]]:
    return [(o.sourceId, o.inputId, o.gain) for o in routes(world, client).outputs]


def voice(world, client) -> VoiceAcousticsPacket:
    return world.transport.last_packet_of_type(client, VoiceAcousticsPacket)


def said(world, client) -> list[str]:
    return [
        packet.message
        for packet in world.transport.packets_of_type(
            client, BroadcastChatMessagePacket
        )
    ]


async def microphone_setup(world, **mic):
    """A talker beside a switched-off microphone, and a listener by a far receiver."""
    builder = world.join("Builder", x=30, y=2)
    talker = world.join("Talker", client_id="talker", x=2, y=2)
    listener = world.join("Listener", client_id="listener", x=36, y=35)
    channel = await add_channel(world, builder)
    microphone = await place(
        world,
        builder,
        x=2,
        y=3,
        enabled=False,
        microphone=True,
        micChannel=channel,
        **mic,
    )
    speaker = await place(world, builder, x=35, y=35, channelReceive=channel)
    return builder, talker, listener, microphone, speaker, channel


def test_pickup_fades_smoothly_to_faint_at_the_sensitivity_distance():
    assert [round(pickup_gain(d, 3), 2) for d in (0, 1, 2, 3, 3.1)] == [
        1.0,
        0.77,
        0.33,
        0.1,
        0.0,
    ]


def test_higher_priority_inputs_duck_or_interrupt_lower_ones_while_active():
    def entry(name, priority, behavior, active=True, channel="a"):
        return MixerInput(name, channel, priority, behavior, active, None)

    gains = mix(
        [
            entry("music", 1, "mix"),
            entry("voice", 5, "duck"),
            entry("idle", 9, "interrupt", active=False),
            entry("same", 5, "mix"),
            entry("elsewhere", 1, "mix", channel="b"),
        ]
    )

    assert gains == {
        "music": 0.25,
        "voice": 1.0,
        "idle": 1.0,
        "same": 1.0,
        "elsewhere": 1.0,
    }
    assert mix([entry("music", 1, "mix"), entry("bell", 7, "interrupt")])["music"] == 0


async def test_a_switched_on_microphone_plays_talkers_from_receiving_items(world):
    builder, talker, listener, microphone, speaker, channel = await microphone_setup(
        world
    )

    await switch(world, talker, microphone, True)
    await publish(world, talker)

    assert outputs(world, listener) == [(f"item:{speaker.id}:emit", None, 1.0)]
    assert voices(world, listener) == [("talker", 0.767)]
    # LiveKit forwards the talker to the far listener, who isn't in direct range.
    assert "listener" in voice(world, talker).allowedListenerIds
    assert all(source.id != "talker" for source in voice(world, listener).sources)
    assert "You're live on Lobby through Widget." not in said(world, talker)

    await switch(world, talker, microphone, False)
    assert voices(world, listener) == []
    assert "listener" not in voice(world, talker).allowedListenerIds


async def test_channel_volume_walls_and_voice_permission_shape_pickup(world):
    builder, talker, listener, microphone, speaker, channel = await microphone_setup(
        world
    )
    world.server.channel_service.update_properties(channel, {"volume": 50})
    silent = world.join("Silent", client_id="silent", x=1, y=3, permissions=set())
    await switch(world, builder, microphone, True)
    await publish(world, talker)

    assert outputs(world, listener) == [(f"item:{speaker.id}:emit", None, 0.5)]
    assert [talker_id for talker_id, _ in voices(world, listener)] == ["talker"]
    assert silent.id not in [talker_id for talker_id, _ in voices(world, listener)]


async def test_a_solid_wall_between_talker_and_microphone_blocks_pickup(world):
    builder, talker, listener, microphone, _, _ = await microphone_setup(world)
    mason = world.join("Mason", x=2, y=2)
    world.server.structure_service.add_wall(mason, preset_id="solid", direction="north")
    await switch(world, builder, microphone, True)
    await publish(world, talker)

    assert "talker" not in [talker_id for talker_id, _ in voices(world, listener)]


async def test_people_near_a_talker_still_hear_them_where_they_stand(world):
    builder, talker, listener, microphone, far, channel = await microphone_setup(world)
    near = await place(world, builder, x=5, y=2, channelReceive=channel)
    neighbour = world.join("Neighbour", client_id="neighbour", x=4, y=2)

    await switch(world, builder, microphone, True)
    await publish(world, talker)

    assert "talker" in [source.id for source in voice(world, neighbour).sources]
    assert (f"item:{near.id}:emit", None, 1.0) in outputs(world, neighbour)
    assert "talker" in [talker_id for talker_id, _ in voices(world, neighbour)]
    assert "talker" not in [source.id for source in voice(world, listener).sources]


async def test_talkers_hear_themselves_through_a_receiver_without_forwarding_to_themselves(
    world,
):
    builder, talker, _, microphone, _, channel = await microphone_setup(world)
    await place(world, builder, x=3, y=2, channelReceive=channel)

    await switch(world, builder, microphone, True)
    await publish(world, talker)

    assert "talker" in [talker_id for talker_id, _ in voices(world, talker)]
    assert "talker" not in voice(world, talker).allowedListenerIds


async def test_a_receiver_keeps_its_own_emitted_sound(world):
    builder = world.join("Builder", x=10, y=10)
    channel = await add_channel(world, builder)
    speaker = await place(
        world,
        builder,
        x=10,
        y=11,
        emitSound="sounds/clock.ogg",
        channelReceive=channel,
    )

    projected = world.server.item_runtime.outbound_item(speaker)

    assert projected.params["emitSound"] == "sounds/clock.ogg"
    assert projected.params["channelReceive"] == channel
    assert outputs(world, builder) == [(f"item:{speaker.id}:emit", None, 1.0)]


async def test_a_named_region_output_plays_evenly_to_everyone_inside(world):
    builder = world.join("Builder", x=30, y=30)
    talker = world.join("Talker", client_id="talker", x=31, y=30)
    inside = world.join("Inside", client_id="inside", x=9, y=9)
    outside = world.join("Outside", client_id="outside", x=20, y=20)
    world.server.region_service._store_region(
        NamedRegion(
            id="hall",
            name="Hall",
            startX=0,
            startY=0,
            endX=10,
            endY=10,
            startZ=0,
            endZ=0,
        )
    )
    channel = await add_channel(
        world, builder, regionOutput="named region", region="hall"
    )
    await place(
        world, builder, x=30, y=30, microphone=True, micChannel=channel, enabled=True
    )

    await publish(world, talker)

    assert outputs(world, inside) == [(None, None, 1.0)]
    # The builder stands at the microphone too.
    assert sorted(talker_id for talker_id, _ in voices(world, inside)) == sorted(
        ["talker", builder.id]
    )
    assert outputs(world, outside) == []


@pytest.mark.parametrize(
    ("outside", "heard_by"),
    [
        ("this floor", {"talker", "far"}),
        ("everywhere", {"talker", "far", "upstairs"}),
        ("nowhere", set()),
    ],
)
async def test_input_region_output_outside_every_named_region_plays_as_configured(
    world, outside, heard_by
):
    builder = world.join("Builder", x=31, y=30)
    talker = world.join("Talker", client_id="talker", x=30, y=31)
    world.join("Far", client_id="far", x=60, y=60)
    world.join("Upstairs", client_id="upstairs", x=30, y=31, z=40)
    channel = await add_channel(
        world, builder, regionOutput="input region", outside=outside
    )
    await place(
        world, builder, x=30, y=30, microphone=True, micChannel=channel, enabled=True
    )

    await publish(world, talker)

    hearers = {
        client.id
        for client in world.server.clients.values()
        if "talker" in [talker_id for talker_id, _ in voices(world, client)]
    }
    assert hearers == ({builder.id, *heard_by} if heard_by else set())


async def test_microphone_messages_are_rules_that_name_the_channel(world):
    builder = world.join("Builder", x=2, y=3)
    talker = world.join("Talker", client_id="talker", x=2, y=2)
    channel = await add_channel(world, builder)
    await place(world, builder, x=30, y=30, channelReceive=channel)
    await send(
        world,
        builder,
        {"type": "item_add", "itemType": "widget", "preset": "microphone"},
    )
    microphone = next(
        item for item in world.server.items.values() if item.title == "Microphone"
    )
    assert microphone.params["microphone"] is True
    microphone.x, microphone.y = 2, 3
    await world.server.item_runtime.broadcast_item(microphone)
    assert (await edit(world, builder, microphone, "micChannel", channel)).ok

    await use(world, builder, microphone)
    await publish(world, talker)
    assert "You're live on Lobby through Microphone." in said(world, talker)

    await use(world, builder, microphone)
    assert "You're off Lobby through Microphone." in said(world, talker)


async def test_only_microphones_offer_the_pickup_triggers(world):
    from app.item_rules.editor import _kind_field

    builder = world.join("Builder")
    plain = await place(world, builder, x=1, y=1)
    microphone = await place(world, builder, x=2, y=1, microphone=True)

    def triggers(item):
        return {option["id"] for option in _kind_field("trigger", item)["options"]}

    assert {"mic_picked_up", "mic_released"} <= triggers(microphone)
    assert not {"mic_picked_up", "mic_released"} & triggers(plain)


async def test_several_transmitters_play_together_from_receivers(world):
    builder = world.join("Builder", x=10, y=10)
    channel = await add_channel(world, builder)
    speaker = await place(world, builder, x=10, y=11, channelReceive=channel)
    first = await place(
        world, builder, x=40, y=40, emitSound="sounds/clock.ogg", channelSend=channel
    )
    second = await place(
        world,
        builder,
        x=45,
        y=45,
        emitSound="sounds/clock.ogg",
        channelSend=channel,
        channelLocal=False,
    )

    assert sorted(media(world, builder)) == sorted([(first.id, 1.0), (second.id, 1.0)])
    assert outputs(world, builder) == [(f"item:{speaker.id}:emit", None, 1.0)]
    assert second.params["channelLocal"] is False
    assert not any("only" in issue for issue in _world_issues(world.server))


async def test_a_ducking_microphone_lowers_lower_priority_media_while_enabled(world):
    builder, talker, listener, microphone, speaker, channel = await microphone_setup(
        world, micBehavior="duck", micActivation="while enabled"
    )
    music = await place(
        world, builder, x=60, y=60, emitSound="sounds/clock.ogg", channelSend=channel
    )
    assert media(world, listener) == [(music.id, 1.0)]

    await switch(world, builder, microphone, True)
    assert media(world, listener) == [(music.id, 0.25)]

    await switch(world, builder, microphone, False)
    assert media(world, listener) == [(music.id, 1.0)]


@pytest.mark.parametrize("reason", ["stop", "disconnect", "permission"])
async def test_speaking_interruption_releases_immediately(world, reason):
    builder, talker, listener, microphone, speaker, channel = await microphone_setup(
        world, micBehavior="interrupt"
    )
    music = await place(
        world, builder, x=60, y=60, emitSound="sounds/clock.ogg", channelSend=channel
    )
    await switch(world, builder, microphone, True)
    await publish(world, talker)
    assert media(world, listener) == [(music.id, 1.0)]

    await send(world, talker, {"type": "voice_speaking", "speaking": True})
    assert media(world, listener) == [(music.id, 0.0)]
    if reason == "disconnect":
        await world.server._disconnect_client(talker)
    elif reason == "permission":
        # The test session has no account, so refresh revokes its grants.
        await world.server._send_auth_permissions(talker)
        assert media(world, listener) == [(music.id, 1.0)]
        talker.permissions.add("voice.send")
        await publish(world, talker)
    else:
        # A burst can exhaust the reporting budget before the player mutes.
        for _ in range(20):
            await send(world, talker, {"type": "voice_speaking", "speaking": True})
        await send(world, talker, {"type": "voice_speaking", "speaking": False})
    assert media(world, listener) == [(music.id, 1.0)]


async def test_stale_speaking_report_expires(world, monkeypatch):
    monkeypatch.setattr(channel_routing, "SPEAKING_EXPIRY_SECONDS", 0.02)
    builder, talker, listener, microphone, speaker, channel = await microphone_setup(
        world, micBehavior="interrupt"
    )
    music = await place(
        world, builder, x=60, y=60, emitSound="sounds/clock.ogg", channelSend=channel
    )
    await switch(world, builder, microphone, True)
    await send(world, talker, {"type": "voice_speaking", "speaking": True})
    assert media(world, listener) == [(music.id, 0.0)]
    await asyncio.sleep(0.05)
    assert media(world, listener) == [(music.id, 1.0)]


async def test_rule_sounds_play_on_a_channel_and_interrupt_until_the_last_ends(world):
    builder = world.join("Builder", x=10, y=10)
    channel = await add_channel(world, builder)
    await place(
        world, builder, x=10, y=11, channelReceive=channel, emitSound="sounds/clock.ogg"
    )
    music = await place(
        world, builder, x=60, y=60, emitSound="sounds/clock.ogg", channelSend=channel
    )
    bell = await place(world, builder, x=50, y=50)
    routing = world.server.channel_routing

    await routing.play_sound(bell, channel, "/sounds/a.ogg", None, 0.02, 5, "interrupt")
    await routing.play_sound(bell, channel, "/sounds/b.ogg", None, 0.08, 5, "interrupt")
    sounds = world.transport.packets_of_type(builder, ChannelSoundPacket)
    assert [packet.sound for packet in sounds] == ["/sounds/a.ogg", "/sounds/b.ogg"]
    assert media(world, builder) == [(music.id, 0.0)]
    assert routes(world, builder).outputs[0].localGain == 0

    await asyncio.sleep(0.05)
    assert media(world, builder) == [(music.id, 0.0)]
    await asyncio.sleep(0.08)
    assert routes(world, builder).outputs[0].localGain == 1
    assert media(world, builder) == [(music.id, 1.0)]


async def test_a_play_sound_rule_can_play_on_a_channel_instead_of_the_item(world):
    builder = world.join("Builder", x=10, y=10)
    far = world.join("Far", client_id="far", x=60, y=60)
    channel = await add_channel(world, builder)
    await place(world, builder, x=60, y=61, channelReceive=channel)
    library = world.server.sound_library
    clock = next(
        sound for sound in library.catalog("one-shot") if sound["kind"] == "recording"
    )
    rule = {
        "id": "chime",
        "enabled": True,
        "when": {"kind": "used"},
        "conditions": [],
        "actions": [
            {
                "kind": "play_sound",
                "args": {"sound": f"sound:{clock['id']}", "channel": channel},
            }
        ],
        "cooldownMs": 0,
        "authorId": "preset",
    }
    bell = await place(world, builder, x=10, y=10, rules=validate_rules([rule]))

    await use(world, builder, bell)

    assert world.transport.packets_of_type(far, ChannelSoundPacket)
    assert not world.transport.packets_of_type(far, ItemUseSoundPacket)


async def test_world_issues_name_inputs_and_outputs_that_play_nowhere(world):
    builder = world.join("Builder", x=10, y=10)
    channel = await add_channel(world, builder)
    await place(world, builder, x=10, y=11, microphone=True)
    await place(world, builder, x=12, y=11, microphone=True, micChannel=channel)
    await place(world, builder, x=14, y=11, channelReceive="gone")

    issues = _world_issues(world.server)

    assert "widget, microphone: choose a channel." in issues
    assert any("nothing plays Lobby" in issue for issue in issues)
    assert "widget: it receives a channel that no longer exists." in issues
