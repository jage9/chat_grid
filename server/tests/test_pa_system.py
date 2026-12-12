"""PA channels, PA microphones and the voice routes they give listeners."""

from __future__ import annotations

import json

import pytest

from app.acoustic_zones import client_position_packet
from app.models import (
    BroadcastChatMessagePacket,
    ItemActionResultPacket,
    ItemUpsertPacket,
    NamedRegion,
    VoiceAcousticsPacket,
)
from app.pa_system import pickup_gain
from app.world_readouts import _world_issues

from .test_sound_library import _packet, request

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
    return world.transport.last_packet_of_type(actor, ItemActionResultPacket)


async def use(world, actor, item) -> None:
    world.server.item_runtime.item_last_use_ms.clear()
    await send(world, actor, {"type": "item_use", "itemId": item.id})
    await world.server.item_runtime.rules.settle()


async def publish(world, actor) -> None:
    await world.server.delivery.broadcast(client_position_packet(actor))
    await world.server.item_runtime.rules.settle()


def voice(world, client) -> VoiceAcousticsPacket:
    return world.transport.last_packet_of_type(client, VoiceAcousticsPacket)


def said(world, client) -> list[str]:
    return [
        packet.message
        for packet in world.transport.packets_of_type(
            client, BroadcastChatMessagePacket
        )
    ]


async def offered(world, client, purpose="manage"):
    """The sound library's offered actions for a picker, as the web app lists them."""
    return await _packet(world, client, "list", purpose=purpose)


async def add_channel(world, builder, name="Lobby", purpose="manage") -> str:
    """Add a PA channel through the library's offered action, as the web app does."""
    listing = await offered(world, builder, purpose)
    add = next(row for row in listing.actions if row.id == "add_channel")
    prompt = await _packet(
        world,
        builder,
        "context",
        purpose=purpose,
        interaction=add.executor.action.model_dump(),
    )
    assert prompt.ok and prompt.view.label == "Channel name", prompt.message
    result = await _packet(
        world,
        builder,
        "context",
        purpose=purpose,
        interaction=prompt.view.submit.model_dump(),
        value=name,
    )
    assert result.ok, result.message
    return f"sound:{result.soundId}"


async def place(world, owner, item_type, *, x, y, z=0, **params):
    """Add an item and publish it, as placing one in the world does."""
    item = world.server.item_service.default_item(owner, item_type)
    item.x, item.y, item.z = x, y, z
    item.params.update(params)
    world.server.item_service.add_item(item)
    await world.server.item_runtime.broadcast_item(item)
    return item


async def channel_setup(world):
    """A talker beside a microphone, and a listener by a far speaker on its channel."""
    builder = world.join("Builder", x=2, y=3)
    talker = world.join("Talker", client_id="talker", x=2, y=2)
    listener = world.join("Listener", client_id="listener", x=36, y=35)
    channel = await add_channel(world, builder)
    microphone = await place(world, builder, "pa_microphone", x=2, y=3)
    assert (await edit(world, builder, microphone, "paChannel", channel)).ok
    speaker = await place(world, builder, "widget", x=35, y=35)
    assert (await edit(world, builder, speaker, "emitSound", channel)).ok
    return builder, talker, listener, microphone, speaker


def test_pickup_fades_smoothly_to_faint_at_the_sensitivity_distance():
    assert [round(pickup_gain(d, 3), 2) for d in (0, 1, 2, 3, 3.1)] == [
        1.0,
        0.77,
        0.33,
        0.1,
        0.0,
    ]


async def test_a_switched_on_microphone_plays_a_talker_from_channel_speakers(world):
    builder, talker, listener, microphone, speaker = await channel_setup(world)

    await use(world, builder, microphone)
    await publish(world, talker)

    routes = voice(world, listener).paRoutes
    source = f"item:{speaker.id}:emit"
    # The builder who switched it on stands right at the microphone.
    assert sorted((r.talkerId, r.sourceId, r.gain) for r in routes) == sorted(
        [(builder.id, source, 1.0), ("talker", source, 0.767)]
    )
    # LiveKit forwards the talker to the far listener, who isn't in direct range.
    assert "listener" in voice(world, talker).allowedListenerIds
    assert not voice(world, listener).sources or all(
        source.id != "talker" for source in voice(world, listener).sources
    )
    assert "You're on the PA through PA microphone." in said(world, talker)

    await use(world, builder, microphone)
    assert voice(world, listener).paRoutes == []
    assert "listener" not in voice(world, talker).allowedListenerIds
    assert "You're off the PA through PA microphone." in said(world, talker)


async def test_a_speaker_plays_a_channel_without_a_url(world):
    _, _, listener, _, speaker = await channel_setup(world)

    playback = world.server.item_runtime.sound_playback(speaker)

    assert playback is not None
    assert (playback.kind, playback.url, playback.entryName) == ("pa", None, "Lobby")
    assert playback.channelId == speaker.params["emitSound"].removeprefix("sound:")


async def test_walking_out_of_sensitivity_takes_a_talker_off_the_pa(world):
    builder, talker, listener, microphone, _ = await channel_setup(world)
    await use(world, builder, microphone)
    await publish(world, talker)
    builder.x, builder.y = 30, 30
    await publish(world, builder)

    talker.x, talker.y = 2, 7
    await publish(world, talker)

    assert voice(world, listener).paRoutes == []
    assert said(world, talker)[-1] == "You're off the PA through PA microphone."


async def test_a_solid_wall_between_talker_and_microphone_blocks_pickup(world):
    builder, talker, listener, microphone, _ = await channel_setup(world)
    mason = world.join("Mason", x=2, y=2)
    world.server.structure_service.add_wall(mason, preset_id="solid", direction="north")
    builder.x, builder.y = 30, 30

    await use(world, builder, microphone)
    await publish(world, talker)

    assert voice(world, listener).paRoutes == []


async def test_people_without_voice_permission_are_not_picked_up(world):
    builder, talker, listener, microphone, _ = await channel_setup(world)
    builder.x, builder.y = 30, 30
    talker.permissions.discard("voice.send")

    await use(world, builder, microphone)
    await publish(world, talker)

    assert voice(world, listener).paRoutes == []


async def test_region_modes_play_evenly_to_everyone_in_the_region(world):
    builder = world.join("Builder", x=30, y=30)
    talker = world.join("Talker", client_id="talker", x=5, y=5)
    inside = world.join("Inside", client_id="inside", x=9, y=9)
    outside = world.join("Outside", client_id="outside", x=20, y=20)
    stage = world.join("Stage", client_id="stage", x=30, y=31)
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
    await place(
        world, builder, "pa_microphone", x=5, y=5, paMode="this region", enabled=True
    )

    await publish(world, talker)
    assert [
        (r.talkerId, r.sourceId, r.gain) for r in voice(world, inside).paRoutes
    ] == [("talker", None, 1.0)]
    assert voice(world, outside) is None or voice(world, outside).paRoutes == []

    # A named region is reached from a microphone anywhere.
    named = await place(
        world, builder, "pa_microphone", x=30, y=30, paMode="named region"
    )
    assert (await edit(world, builder, named, "paRegion", "hall")).ok
    await use(world, builder, named)
    await publish(world, stage)
    assert ("stage", None) in [
        (r.talkerId, r.sourceId) for r in voice(world, inside).paRoutes
    ]


@pytest.mark.parametrize(
    ("outside", "heard_by"),
    [
        ("this floor", {"talker", "far"}),
        ("everywhere", {"talker", "far", "upstairs"}),
        ("nowhere", set()),
    ],
)
async def test_this_region_outside_every_named_region_plays_as_configured(
    world, outside, heard_by
):
    builder = world.join("Builder", x=30, y=30, z=2)
    talker = world.join("Talker", client_id="talker", x=5, y=5)
    far = world.join("Far", client_id="far", x=45, y=45)
    upstairs = world.join("Upstairs", client_id="upstairs", x=5, y=5, z=1)
    microphone = await place(
        world, builder, "pa_microphone", x=5, y=5, paMode="this region"
    )
    assert (await edit(world, builder, microphone, "paOutside", outside)).ok
    assert (await edit(world, builder, microphone, "enabled", True)).ok

    await publish(world, talker)

    def hears(client):
        packet = voice(world, client)
        return packet is not None and ("talker", None) in [
            (r.talkerId, r.sourceId) for r in packet.paRoutes
        ]

    # The talker hears themselves whenever anyone on their floor does.
    assert {c.id for c in (talker, far, upstairs) if hears(c)} == heard_by
    # Someone is told they are on the PA only when it plays somewhere.
    told = "You're on the PA through PA microphone." in said(world, talker)
    assert told == bool(heard_by)
    issues = [i for i in _world_issues(world.server) if "PA microphone" in i]
    assert issues == (
        [
            "PA microphone, PA microphone: it is not in a named region, and it "
            "plays nowhere outside them."
        ]
        if outside == "nowhere"
        else []
    )


async def test_using_a_microphone_switches_it_through_its_rules(world):
    builder, talker, _, microphone, _ = await channel_setup(world)

    await use(world, builder, microphone)

    assert microphone.params["enabled"] is True
    assert "You turn on PA microphone." in said(world, builder)
    assert "Builder turns on PA microphone." in said(world, talker)

    await use(world, builder, microphone)
    assert microphone.params["enabled"] is False
    assert {
        "You turn off PA microphone.",
        "You're off the PA through PA microphone.",
    } <= set(said(world, builder)[-2:])


async def test_pa_messages_are_editable_rules_that_name_where_it_plays(world):
    builder, talker, _, microphone, _ = await channel_setup(world)
    picked_up = next(
        rule
        for rule in microphone.params["rules"]
        if rule["when"]["kind"] == "pa_picked_up"
    )
    picked_up["actions"][0]["args"]["text"] = "{actor}, you're live on {result}."

    await use(world, builder, microphone)
    await publish(world, talker)

    assert "Talker, you're live on Lobby." in said(world, talker)


async def test_channel_field_takes_only_pa_channels(world):
    builder = world.join("Builder")
    microphone = await place(world, builder, "pa_microphone", x=20, y=20)
    channel = await add_channel(world, builder, "Song", purpose="pa")
    clock = next(
        sound["id"]
        for sound in (
            await request(world, builder, "list", purpose="continuous")
        ).sounds
        if sound["kind"] == "recording"
    )

    refused = await edit(world, builder, microphone, "paChannel", f"sound:{clock}")
    accepted = await edit(world, builder, microphone, "paChannel", channel)

    assert not refused.ok and "PA channel" in refused.message
    assert accepted.ok
    listed = (await request(world, builder, "list", purpose="pa")).sounds
    assert [sound["kind"] for sound in listed] == ["pa"]
    ambiance = (await request(world, builder, "list", purpose="ambiance")).sounds
    assert all(sound["kind"] != "pa" for sound in ambiance)


async def test_the_library_offers_channels_without_links_files_tests_or_urls(world):
    builder = world.join("Builder")
    channel = (await add_channel(world, builder)).removeprefix("sound:")

    picker = await offered(world, builder, "pa")
    managed = await offered(world, builder)

    assert [row.id for row in picker.actions] == ["add_channel"]
    assert [row.id for row in managed.actions] == ["add_link", "add_channel"]
    assert [row.id for row in managed.resourceActions[channel]] == [
        "rename",
        "set_volume",
        "remove",
    ]
    ambiance = await offered(world, builder, "ambiance")
    assert "add_channel" not in [row.id for row in ambiance.actions]


async def test_talkers_hear_themselves_through_a_speaker_without_forwarding_to_themselves(
    world,
):
    builder, talker, listener, microphone, _ = await channel_setup(world)
    near = await place(world, builder, "widget", x=3, y=2)
    assert (
        await edit(world, builder, near, "emitSound", microphone.params["paChannel"])
    ).ok

    await use(world, builder, microphone)
    await publish(world, talker)

    own = voice(world, talker)
    assert ("talker", f"item:{near.id}:emit") in {
        (route.talkerId, route.sourceId) for route in own.paRoutes
    }
    # The browser plays its own microphone; LiveKit never forwards it back.
    assert "talker" not in own.allowedListenerIds


async def test_world_issues_name_microphones_that_play_to_nowhere(world):
    builder = world.join("Builder")
    channel = await add_channel(world, builder, "Stage")
    await place(world, builder, "pa_microphone", x=1, y=1)
    lonely = await place(world, builder, "pa_microphone", x=2, y=1)
    assert (await edit(world, builder, lonely, "paChannel", channel)).ok
    await place(
        world,
        builder,
        "pa_microphone",
        x=3,
        y=1,
        paMode="named region",
        paRegion="Attic",
    )
    await place(world, builder, "pa_microphone", x=4, y=1, paMode="this region")

    issues = [
        issue for issue in _world_issues(world.server) if "PA microphone" in issue
    ]

    assert sorted(issues) == sorted(
        [
            "PA microphone, PA microphone: choose a PA channel.",
            "PA microphone, PA microphone: no item plays Stage. Choose the channel as an item's emitted sound to make it a speaker.",
            "PA microphone, PA microphone: no named region is called Attic.",
        ]
    )


async def add_stream(world, builder, monkeypatch, name="Station") -> str:
    monkeypatch.setattr("app.sound_library.probe_sound", lambda url, kind: (url, []))
    added = await request(
        world,
        builder,
        "add_link",
        name=name,
        url="http://radio.test/live",
        kind="stream",
    )
    assert added.ok, added.message
    return f"sound:{added.soundId}"


def upserted(world, client, item):
    """The last copy of an item a client was sent."""
    return [
        packet.item
        for packet in world.transport.packets_of_type(client, ItemUpsertPacket)
        if packet.item.id == item.id
    ][-1]


async def transmitter_setup(world, monkeypatch, item_type="widget"):
    builder, talker, listener, microphone, speaker = await channel_setup(world)
    stream = await add_stream(world, builder, monkeypatch)
    transmitter = await place(world, builder, item_type, x=20, y=20)
    assert (await edit(world, builder, transmitter, "emitSound", stream)).ok
    assert (
        await edit(
            world, builder, transmitter, "paChannel", microphone.params["paChannel"]
        )
    ).ok
    return builder, talker, listener, microphone, speaker, transmitter


@pytest.mark.parametrize("item_type", ["widget", "radio_station"])
async def test_a_transmitter_sends_its_stream_to_channel_speakers_until_switched_off(
    world, monkeypatch, item_type
):
    builder, _, listener, _, speaker, transmitter = await transmitter_setup(
        world, monkeypatch, item_type
    )

    playing = upserted(world, listener, speaker).soundPlayback
    assert playing is not None
    assert (playing.kind, playing.url, playing.entryName) == (
        "stream",
        "http://radio.test/live",
        "Station",
    )
    assert playing.channelId == speaker.params["emitSound"].removeprefix("sound:")
    # The transmitter sends instead of playing where it stands.
    sent = upserted(world, listener, transmitter).soundPlayback
    assert sent is not None and sent.url is None

    assert (await edit(world, builder, transmitter, "enabled", False)).ok

    silent = upserted(world, listener, speaker).soundPlayback
    assert silent is not None
    assert (silent.kind, silent.url) == ("pa", None)


async def test_microphones_still_reach_speakers_playing_a_stream(world, monkeypatch):
    builder, talker, listener, microphone, speaker, _ = await transmitter_setup(
        world, monkeypatch
    )

    await use(world, builder, microphone)
    builder.x, builder.y = 30, 30
    await publish(world, builder)
    await publish(world, talker)

    assert [(r.talkerId, r.sourceId) for r in voice(world, listener).paRoutes] == [
        ("talker", f"item:{speaker.id}:emit")
    ]


async def test_a_speaker_carries_the_channel_volume_on_voices_and_streams(
    world, monkeypatch
):
    builder, talker, listener, microphone, speaker, _ = await transmitter_setup(
        world, monkeypatch
    )
    channel = microphone.params["paChannel"].removeprefix("sound:")
    turned = await request(world, builder, "set_volume", soundId=channel, volume=50)
    assert turned.ok, turned.message

    await use(world, builder, microphone)
    builder.x, builder.y = 30, 30
    await publish(world, builder)
    talker.x, talker.y = 2, 3
    await publish(world, talker)

    assert [r.gain for r in voice(world, listener).paRoutes] == [0.5]
    assert upserted(world, listener, speaker).soundPlayback.gain == 0.5


async def test_the_send_field_takes_only_pa_channels(world, monkeypatch):
    builder = world.join("Builder")
    stream = await add_stream(world, builder, monkeypatch)
    widget = await place(world, builder, "widget", x=20, y=20)
    assert (await edit(world, builder, widget, "emitSound", stream)).ok

    refused = await edit(world, builder, widget, "paChannel", stream)

    assert not refused.ok and "PA channel" in refused.message


async def test_world_issues_name_a_channel_with_two_transmitters_on(world, monkeypatch):
    builder, *_, transmitter = await transmitter_setup(world, monkeypatch)
    second = await place(world, builder, "widget", x=21, y=20, title="Jukebox")
    assert (
        await edit(world, builder, second, "emitSound", transmitter.params["emitSound"])
    ).ok
    assert (
        await edit(world, builder, second, "paChannel", transmitter.params["paChannel"])
    ).ok

    assert "Lobby: 2 items send to it at once; only widget plays." in _world_issues(
        world.server
    )


async def test_only_microphones_offer_the_pa_triggers(world):
    from app.item_rules.editor import _kind_field

    builder = world.join("Builder")
    microphone = await place(world, builder, "pa_microphone", x=1, y=1)
    widget = await place(world, builder, "widget", x=2, y=1)

    def offered(item):
        return {option["id"] for option in _kind_field("trigger", item)["options"]}

    assert {"pa_picked_up", "pa_released"} <= offered(microphone)
    assert not {"pa_picked_up", "pa_released"} & offered(widget)


async def test_people_near_a_talker_on_the_pa_still_hear_them_where_they_stand(world):
    builder, talker, listener, microphone, far_speaker = await channel_setup(world)
    channel = microphone.params["paChannel"]
    near_speaker = await place(world, builder, "widget", x=5, y=2)
    assert (await edit(world, builder, near_speaker, "emitSound", channel)).ok
    neighbour = world.join("Neighbour", client_id="neighbour", x=4, y=2)

    await use(world, builder, microphone)
    await publish(world, talker)

    # Beside the talker and a speaker: their voice where they stand, and over the PA.
    heard = voice(world, neighbour)
    assert "talker" in [source.id for source in heard.sources]
    assert ("talker", f"item:{near_speaker.id}:emit") in [
        (r.talkerId, r.sourceId) for r in heard.paRoutes
    ]
    # Out of direct range: only the PA.
    far = voice(world, listener)
    assert "talker" not in [source.id for source in far.sources]
    assert ("talker", f"item:{far_speaker.id}:emit") in [
        (r.talkerId, r.sourceId) for r in far.paRoutes
    ]
