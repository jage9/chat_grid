"""Persistent grid-owned sound selections for rules and widgets."""

import json

import pytest

from app.item_definitions import ItemDefinition
from app.protocol_models.audio import ItemUseSoundPacket
from .test_item_rules import place, rule, use
from .test_sound_library import request


def play(reference, mode="sequential"):
    return {"kind": "play_sound", "args": {"sound": reference, "mode": mode}}


def playlist(world, name="Chimes"):
    library = world.server.sound_library
    return "sound:" + library.save_playlist(
        None, name, ["builtin-roll", "builtin-clock", "builtin-spin"]
    )


def heard(world, actor):
    return [p.sound for p in world.transport.packets_of_type(actor, ItemUseSoundPacket)]


@pytest.mark.parametrize("mode", ["sequential", "shuffle"])
@pytest.mark.parametrize("consumer", ["widget", "rule"])
async def test_order_survives_saved_world_and_cleans_up_at_round_end(
    make_world, mode, consumer
):
    world = make_world()
    actor = world.join("Builder")
    ref = playlist(world)
    params = (
        dict(useSound=ref, useSoundSelection=mode)
        if consumer == "widget"
        else dict(rules=[rule([play(ref, mode)])])
    )
    item = place(world, actor, **params)

    async def fire(grid, user, source):
        if consumer == "widget":
            await grid.server.item_runtime._play_item_use_sound(source)
        else:
            result = await use(grid, user, source)
            assert result.ok, result.message

    await fire(world, actor, item)
    assert item.ruleState
    saved_items = json.loads(json.dumps(world.server.item_service.dump_state()))
    restored = make_world()
    restored.server.sound_library.restore_state(world.server.sound_library.dump_state())
    restored.server.item_service.restore_state(saved_items)
    current = restored.server.item_service.items[item.id]
    listener = restored.join("Builder", user_id=actor.user_id)
    for _ in range(2):
        await fire(restored, listener, current)
    order = heard(world, actor) + heard(restored, listener)
    expected = ["/sounds/roll.ogg", "/sounds/clock.ogg", "/sounds/spin.ogg"]
    if mode == "sequential":
        assert order == expected
    else:
        assert sorted(order) == sorted(expected)
    assert current.ruleState == {}
    assert current.version == item.version


async def test_linked_replacement_revises_definition_once_and_resets_each_placement(
    world,
):
    owner = world.join("Editor")
    before, after = playlist(world), playlist(world, "Same tracks")
    items = world.server.item_service
    original = place(
        world,
        owner,
        useSound=before,
        useSoundSelection="sequential",
        rules=[rule([play(before)])],
    )
    linked = place(world, owner)
    definition = ItemDefinition.from_item(original)
    for item in (original, linked):
        items.attach_definition(item, definition)
        await use(world, owner, item)
    assert heard(world, owner) == ["/sounds/roll.ogg"] * 4
    result = await request(
        world, owner, "replace_all", soundId=before[6:], replacementId=after[6:]
    )
    assert result.ok and result.message == "Replaced 4 sound assignments."
    items.restore_state(items.dump_state())
    for item in (original, linked):
        current = items.items[item.id]
        assert current.definitionRevision == definition.revision + 1
        assert (
            current.params["useSound"]
            == current.params["rules"][0]["actions"][0]["args"]["sound"]
            == after
        )
        assert current.ruleState == {}


async def test_unavailable_list_clears_stale_memory_and_does_not_split_a_stack(world):
    from .test_item_stacks import held, send

    owner = world.join("Owner", x=4, y=4)
    ref = playlist(world)
    copies = [place(world, owner, rules=[rule([play(ref)])]) for _ in range(3)]
    for item in copies:
        item.stackable = True
    engine = world.server.item_runtime.rules
    await engine.run_rule(copies[0], copies[0].params["rules"][0], owner)
    assert copies[0].ruleState
    world.server.sound_library.restore_state([])
    for item in copies[:2]:
        await engine.run_rule(item, item.params["rules"][0], owner)
        assert not item.ruleState
    for item in copies:
        assert (await send(world, owner, {"type": "item_pickup", "itemId": item.id})).ok
    assert [item.quantity for item in held(world, owner)] == [3]


async def test_save_rechecks_playlist_after_the_picker_closed(world):
    from .test_item_rules_editor import Editor

    owner = world.join("Builder")
    ref = playlist(world)
    item = place(world, owner)
    editor = Editor(world, owner, item)
    await editor.open()
    await editor.choose("Add rule")
    await editor.choose("Add action")
    await editor.choose("Kind")
    await editor.choose("Play sound")
    choice = await editor.choose("Sound")
    assert (await editor.send(choice.view.submit, ref)).ok
    await editor.send(editor.view.back)
    world.server.sound_library.restore_state([])
    result = await editor.choose("Save rule")
    assert not result.ok and "no longer available" in result.message
    assert item.params["rules"] == []


async def test_replace_during_wait_retires_old_action_and_resets_pick_memory(world):
    from .test_item_rules import chat, say

    owner = world.join("Builder")
    ref = playlist(world)
    pick = {
        "kind": "pick_random",
        "args": {"choices": "Red, Blue", "mode": "sequential"},
    }
    pause = {"kind": "wait", "args": {"seconds": 1}}
    item = place(
        world, owner, rules=[rule([pick, say("{result}", "actor"), pause, play(ref)])]
    )

    async def replace_during_wait(_seconds):
        if item.params["rules"][0]["actions"][-1]["args"]["sound"] == ref:
            assert (
                await request(
                    world,
                    owner,
                    "replace_all",
                    soundId=ref[6:],
                    replacementId="builtin-clock",
                )
            ).ok

    world.server.item_runtime.rules.sleep = replace_during_wait
    await use(world, owner, item)
    assert chat(world, owner)[-1] == "Red"
    assert not heard(world, owner)
    world.transport.clear()
    await use(world, owner, item)
    assert chat(world, owner)[-1] == "Red"
    assert heard(world, owner) == ["/sounds/clock.ogg"]


async def test_rule_reset_restarts_only_rule_order(world):
    from .test_item_rules_editor import Editor

    owner = world.join("Owner")
    ref = playlist(world)
    item = place(
        world,
        owner,
        useSound=ref,
        useSoundSelection="sequential",
        rules=[rule([play(ref)])],
    )
    await use(world, owner, item)
    assert heard(world, owner) == ["/sounds/roll.ogg"] * 2
    editor = Editor(world, owner, item)
    await editor.variables()
    assert (await editor.choose("Reset")).ok
    world.transport.clear()
    await use(world, owner, item)
    assert sorted(heard(world, owner)) == ["/sounds/clock.ogg", "/sounds/roll.ogg"]
