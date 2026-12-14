"""Presets: ready-made items in the add-item list built from existing types."""

from __future__ import annotations

import json

from app.models import BroadcastChatMessagePacket, ItemActionResultPacket

from .conftest import World


async def add(world: World, client, item_type: str, preset: str | None = None):
    packet = {"type": "item_add", "itemType": item_type}
    if preset is not None:
        packet["preset"] = preset
    await world.server._handle_message(client, json.dumps(packet))
    return world.transport.last_packet_of_type(client, ItemActionResultPacket)


async def use(world: World, client, item_id: str) -> list[str]:
    world.server.item_runtime.item_last_use_ms.clear()
    world.transport.clear()
    await world.server._handle_message(
        client, json.dumps({"type": "item_use", "itemId": item_id})
    )
    await world.server.item_runtime.rules.settle()
    return [
        packet.message
        for packet in world.transport.packets_of_type(
            client, BroadcastChatMessagePacket
        )
    ]


async def no_wait(_seconds: float) -> None:
    return None


async def test_presets_are_offered_and_create_their_configured_item(world: World):
    builder = world.join("Builder", x=20, y=20)
    presets = world.server._build_ui_definitions()["itemPresets"]
    assert [(p["id"], p["type"]) for p in presets] == [
        ("coin", "widget"),
        ("dice", "widget"),
        ("magic_8_ball", "widget"),
        ("microphone", "widget"),
        ("sign", "widget"),
        ("switch", "widget"),
        ("teleporter", "widget"),
        ("wheel", "widget"),
    ]

    result = await add(world, builder, "widget", "magic_8_ball")
    assert result.ok and result.message.startswith("You placed Magic 8-ball")
    ball = world.server.items[result.itemId]
    assert ball.type == "widget" and ball.title == "Magic 8-ball"
    assert [entry["id"] for entry in ball.params["rules"]] == ["spin"]
    assert "useTextSelf" not in ball.params
    spaces = ball.params["ruleVariables"][0]
    assert spaces["name"] == "spaces" and spaces["shown"]


async def test_unknown_or_mismatched_preset_is_refused(world: World):
    builder = world.join("Builder", x=20, y=20)
    before = len(world.server.items)
    assert not (await add(world, builder, "widget", "jukebox")).ok
    assert not (await add(world, builder, "clock", "coin")).ok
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


async def test_magic_8_ball_answers_after_its_wait_with_comma_answers(
    world: World, monkeypatch
):
    from app.choice_list import split_choices
    from app.item_rules.kinds import actions

    builder = world.join("Builder", x=20, y=20)
    nearby = world.join("Near", x=21, y=20)
    world.server.item_runtime.rules.sleep = no_wait
    monkeypatch.setattr(actions.random, "choice", lambda choices: choices[5])
    ball = (await add(world, builder, "widget", "magic_8_ball")).itemId
    heard = await use(world, builder, ball)
    answers = split_choices(
        world.server.items[ball].params["ruleVariables"][0]["initial"]
    )
    assert len(answers) == 20 and answers[5] == "As I see it, yes"
    assert heard == ["You shake Magic 8-ball.", "The 8-ball says: As I see it, yes"]
    others = [
        packet.message
        for packet in world.transport.packets_of_type(
            nearby, BroadcastChatMessagePacket
        )
    ]
    assert others == [
        "Builder shakes Magic 8-ball.",
        "The 8-ball says: As I see it, yes",
    ]
    assert world.server.items[ball].params["enabled"] is True


async def test_dice_roll_their_shown_number_and_sides(world: World, monkeypatch):
    from app.item_rules.kinds import actions

    builder = world.join("Builder", x=20, y=20)
    nearby = world.join("Near", x=21, y=20)
    monkeypatch.setattr(actions.random, "randint", lambda low, high: high)
    dice = world.server.items[(await add(world, builder, "widget", "dice")).itemId]
    from app.item_editor import editor_fields

    ids = [row["id"] for row in editor_fields(dice)]
    assert ids[ids.index("description") + 1 : ids.index("description") + 3] == [
        "var:number",
        "var:sides",
    ]
    # The roll is announced first, then the result after the short wait.
    assert await use(world, builder, dice.id) == ["You roll Dice.", "6, 6 (total 12)."]
    assert [
        packet.message
        for packet in world.transport.packets_of_type(
            nearby, BroadcastChatMessagePacket
        )
    ] == ["Builder rolls Dice.", "6, 6 (total 12)."]
    world.server.item_runtime.apply_field(dice, "var:number", 3, ("x", "x"))
    world.server.item_runtime.apply_field(dice, "var:sides", 20, ("x", "x"))
    assert await use(world, builder, dice.id) == [
        "You roll Dice.",
        "20, 20, 20 (total 60).",
    ]


async def test_coin_plays_its_own_sound_and_a_plain_wheel_spins(world: World):
    from app.protocol_models.audio import ItemUseSoundPacket

    builder = world.join("Builder", x=20, y=20)
    for preset, sound in (("coin", "coin.ogg"), ("wheel", "spin.ogg")):
        result = await add(world, builder, "widget", preset)
        world.server.item_runtime.item_last_use_ms.clear()
        await world.server._handle_message(
            builder, json.dumps({"type": "item_use", "itemId": result.itemId})
        )
        event = world.transport.last_packet_of_type(builder, ItemUseSoundPacket)
        assert event.itemId == result.itemId and event.sound.endswith(sound)


async def test_presets_set_their_own_use_cooldowns(world: World, monkeypatch):
    builder = world.join("Builder", x=20, y=20)
    expected = {
        "wheel": (4000, [3]),
        "dice": (1000, [0.5]),
        "magic_8_ball": (3000, [2]),
        "coin": (2000, [1]),
        "sign": (0, []),
    }
    for preset, (cooldown, waits) in expected.items():
        item = world.server.items[(await add(world, builder, "widget", preset)).itemId]
        assert item.params["useCooldownMs"] == cooldown, preset
        assert [
            part["args"]["seconds"]
            for entry in item.params["rules"]
            for part in entry["actions"]
            if part["kind"] == "wait"
        ] == waits, preset

    ball = item = world.server.items[
        (await add(world, builder, "widget", "magic_8_ball")).itemId
    ]
    now = [50_000]
    monkeypatch.setattr(world.server.item_service, "now_ms", lambda: now[0])
    for at, allowed in ((50_000, True), (52_000, False), (53_000, True)):
        now[0] = at
        await world.server._handle_message(
            builder, json.dumps({"type": "item_use", "itemId": ball.id})
        )
        result = world.transport.last_packet_of_type(builder, ItemActionResultPacket)
        assert result.ok is allowed, at
