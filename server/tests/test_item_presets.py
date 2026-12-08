"""Presets: ready-made items in the add-item list built from existing types."""

from __future__ import annotations

import json

from app.models import ItemActionResultPacket

from .conftest import World


async def add(world: World, client, item_type: str, preset: str | None = None):
    packet = {"type": "item_add", "itemType": item_type}
    if preset is not None:
        packet["preset"] = preset
    await world.server._handle_message(client, json.dumps(packet))
    return world.transport.last_packet_of_type(client, ItemActionResultPacket)


async def test_presets_are_offered_and_create_their_configured_item(world: World):
    builder = world.join("Builder", x=20, y=20)
    presets = world.server._build_ui_definitions()["itemPresets"]
    assert [(p["id"], p["type"]) for p in presets] == [
        ("coin", "wheel"),
        ("magic_8_ball", "wheel"),
    ]

    result = await add(world, builder, "wheel", "magic_8_ball")
    assert result.ok and result.message.startswith("You placed Magic 8-ball (wheel)")
    ball = world.server.items[result.itemId]
    assert ball.type == "wheel" and ball.title == "Magic 8-ball"
    assert "It is certain" in ball.params["spaces"]
    assert ball.params["useTextSelf"] == "You shake {item}."
    assert ball.params["resultText"] == "The 8-ball says: {result}"


async def test_unknown_or_mismatched_preset_is_refused(world: World):
    builder = world.join("Builder", x=20, y=20)
    before = len(world.server.items)
    assert not (await add(world, builder, "wheel", "jukebox")).ok
    assert not (await add(world, builder, "dice", "coin")).ok
    assert len(world.server.items) == before


def test_every_preset_validates_against_its_type(world: World):
    from app.item_presets import ITEM_PRESETS, apply_preset

    client = world.join("Builder", x=20, y=20)
    for preset_id, preset in ITEM_PRESETS.items():
        item = world.server.item_service.default_item(client, preset["type"])
        apply_preset(item, preset_id)
        assert item.title == preset["title"]


def test_quoted_choices_keep_their_commas():
    from app.choice_list import join_choices, split_choices

    text = 'Yes, "As I see it, yes", "She said ""no""", Don\'t'
    choices = split_choices(text)
    assert choices == ["Yes", "As I see it, yes", 'She said "no"', "Don't"]
    assert split_choices(join_choices(choices)) == choices
    assert join_choices(choices) == text


async def test_magic_8_ball_answers_include_comma_answers(world: World):
    builder = world.join("Builder", x=20, y=20)
    result = await add(world, builder, "wheel", "magic_8_ball")
    ball = world.server.items[result.itemId]
    from app.choice_list import split_choices

    answers = split_choices(ball.params["spaces"])
    assert len(answers) == 20
    assert "As I see it, yes" in answers and "Reply hazy, try again" in answers


async def test_coin_plays_its_own_sound_and_a_plain_wheel_still_spins(world: World):
    from app.protocol_models.audio import ItemUseSoundPacket

    builder = world.join("Builder", x=20, y=20)
    for preset, sound in (("coin", "coin.ogg"), (None, "spin.ogg")):
        result = await add(world, builder, "wheel", preset)
        world.server.item_runtime.item_last_use_ms.clear()
        await world.server._handle_message(
            builder, json.dumps({"type": "item_use", "itemId": result.itemId})
        )
        event = world.transport.last_packet_of_type(builder, ItemUseSoundPacket)
        assert event.itemId == result.itemId and event.sound.endswith(sound)
