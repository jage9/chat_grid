"""Exercise effect controls using the same websocket operations as the browser."""

import asyncio
import json

import pytest

from app.models import AmbianceRegion
from app.models import NamedRegion
from app.rectangle_editor import public_entity
from .conftest import make_teleporter


async def edit(
    world,
    actor,
    target,
    key="",
    page="chain",
    action="",
    token="",
    voice=None,
    value=None,
):
    await world.server._handle_message(
        actor,
        json.dumps(
            {
                "type": "effect_editor",
                "target": target,
                "targetId": key,
                "page": page,
                "action": action,
                "revision": token,
                "requestId": "editor",
                "voice": voice or [],
                "value": value,
            }
        ),
    )
    return next(
        p
        for p in reversed(world.transport.packets_to(actor))
        if isinstance(p, dict) and p.get("type") == "effect_editor_result"
    )


@pytest.mark.parametrize("change", ["permission", "removed"])
async def test_world_effect_edit_waits_and_rechecks_state_after_checkpoint(
    world, change
):
    actor = world.join("Editor", permissions={"item.edit.own"})
    item = make_teleporter(world.server, actor)
    world.server.item_service.add_item(item)
    opened = await edit(world, actor, "item", item.id)
    async with world.server._world_gate.operation(exclusive=True):
        task = asyncio.create_task(
            edit(world, actor, "item", item.id, "add", "add:delay", opened["revision"])
        )
        await asyncio.sleep(0)
        assert not task.done()
        assert item.params.get("emitEffects", []) == []
        if change == "permission":
            actor.permissions = set()
        else:
            world.server.items.pop(item.id)
    result = await task
    assert not result["ok"]
    assert item.params.get("emitEffects", []) == []


async def test_local_voice_preferences_remain_available_during_checkpoint(world):
    actor = world.join("Speaker")
    async with world.server._world_gate.operation(exclusive=True):
        result = await asyncio.wait_for(edit(world, actor, "voice"), timeout=1)
    assert result["ok"]


async def test_item_effects_are_live_revision_bound_and_permission_checked(world):
    actor = world.join("Editor", permissions={"item.edit.own"})
    item = make_teleporter(world.server, actor)
    world.server.item_service.add_item(item)
    opened = await edit(world, actor, "item", item.id)
    assert opened["rows"][0]["id"] == "open:add"
    added = await edit(
        world, actor, "item", item.id, "add", "add:delay", opened["revision"]
    )
    assert (
        added["page"] == "0"
        and added["rows"][0]["label"] == "Base delay, 20 milliseconds"
    )
    assert added["rows"][0]["valueType"] == "number"
    assert added["rows"][0]["displayValue"] == "20 milliseconds"
    accepted = await edit(
        world, actor, "item", item.id, "0", "amount:pageUp", added["revision"]
    )
    assert (
        accepted["rows"][1]["label"] == "Delay per square, 0.1 milliseconds per square"
    )
    assert accepted["rows"][1]["displayValue"] == "0.1 milliseconds per square"
    retired = await edit(
        world, actor, "item", item.id, "0", "amount:10", accepted["revision"]
    )
    assert not retired["ok"] and item.params["emitEffects"] == accepted["chain"]
    stale = await edit(world, actor, "item", item.id, "0", "remove", added["revision"])
    assert (
        stale["message"]
        and stale["chain"] == accepted["chain"] == item.params["emitEffects"]
    )
    actor.permissions = set()
    denied = await edit(
        world, actor, "item", item.id, "0", "remove", accepted["revision"]
    )
    assert not denied["ok"] and item.params["emitEffects"] == accepted["chain"]


async def test_ambiance_and_voice_offer_same_editing_and_separate_state(world):
    actor = world.join("Editor", permissions={"world.structure.edit"})
    region = AmbianceRegion(
        id="region",
        name="Hangar",
        soundId="rain",
        startZ=0,
        endZ=0,
        startX=1,
        startY=1,
        endX=2,
        endY=2,
    )
    world.server.ambiance_service.ambiances[region.id] = region
    for target, key in (("ambiance", region.id), ("voice", "")):
        state = await edit(world, actor, target, key)
        for cmd, page in (
            ("add:tremolo", "add"),
            ("add:wah", "add"),
            ("up", "1"),
            ("bypass", "0"),
            ("remove", "1"),
        ):
            state = await edit(
                world,
                actor,
                target,
                key,
                page,
                cmd,
                state["revision"],
                state["chain"] if target == "voice" else [],
            )
            assert state["ok"], (target, cmd, state["message"])
            assert not state["message"], (target, cmd, state["message"])
        assert [(s["effect"], s["bypass"]) for s in state["chain"]] == [("wah", True)]
    assert len(region.effects) == 1 and region.effects[0].effect == "wah"
    summary = await edit(world, actor, "ambiance", region.id)
    assert "Rate, 50 percent, 2.00 Hz" in summary["rows"][0]["label"]


async def test_add_effect_help_describes_what_the_builder_will_hear(world):
    actor = world.join("Editor", permissions={"item.edit.own"})
    item = make_teleporter(world.server, actor)
    world.server.item_service.add_item(item)
    opened = await edit(world, actor, "item", item.id)
    choices = await edit(
        world, actor, "item", item.id, "chain", "open:add", opened["revision"]
    )
    descriptions = {row["id"]: row["tooltip"] for row in choices["rows"]}
    assert len(descriptions) == 10
    for effect, sound in (
        ("reverb", "reflecting"),
        ("delay", "delay"),
        ("echo", "fading"),
        ("flanger", "swirling"),
        ("high_pass", "brighter"),
        ("low_pass", "muffled"),
        ("distortion", "rough"),
        ("tremolo", "pulse"),
        ("ring_modulation", "metallic"),
        ("wah", "resonant"),
    ):
        assert sound in descriptions[f"add:{effect}"]
    voice = await edit(world, actor, "voice")
    voice_choices = await edit(
        world, actor, "voice", page="chain", action="open:add", token=voice["revision"]
    )
    assert (
        next(row for row in voice_choices["rows"] if row["id"] == "add:delay")[
            "tooltip"
        ]
        == "Play your voice after a fixed delay."
    )


async def test_context_actions_offer_current_stage_controls_and_recheck_permissions(
    world,
):
    actor = world.join("Editor", permissions={"item.edit.own"})
    item = make_teleporter(world.server, actor)
    world.server.item_service.add_item(item)
    state = await edit(world, actor, "item", item.id)
    for effect in ("delay", "echo"):
        state = await edit(
            world, actor, "item", item.id, "add", f"add:{effect}", state["revision"]
        )
    chain = await edit(world, actor, "item", item.id)
    assert "fixed delay" in chain["rows"][0]["tooltip"]
    controls = await edit(world, actor, "item", item.id, "0")
    help_by_id = {row["id"]: row["tooltip"] for row in controls["rows"]}
    assert "listener at the source" in help_by_id["value"]
    assert "distance" in help_by_id["amount"]
    assert [action["id"] for action in chain["rows"][0]["contextActions"]] == [
        "preview",
        "controls",
        "bypass",
        "down",
        "remove",
    ]
    actions = chain["rows"][1]["contextActions"]
    assert [action["id"] for action in actions] == [
        "preview",
        "controls",
        "bypass",
        "up",
        "remove",
    ]
    earlier = next(action for action in actions if action["id"] == "up")
    actor.permissions = set()
    denied = await edit(
        world,
        actor,
        "item",
        item.id,
        earlier["page"],
        earlier["action"],
        chain["revision"],
    )
    assert not denied["ok"]
    assert [stage["effect"] for stage in item.params["emitEffects"]] == [
        "delay",
        "echo",
    ]
    # Moving from the list stays on the list, with the moved effect selected.
    actor.permissions = {"item.edit.own"}
    moved = await edit(
        world,
        actor,
        "item",
        item.id,
        earlier["page"],
        earlier["action"],
        chain["revision"],
    )
    assert moved["ok"] and moved["page"] == "chain"
    assert moved["selectedId"] == "open:0" and moved["title"] == "Effects"
    assert [stage["effect"] for stage in item.params["emitEffects"]] == [
        "echo",
        "delay",
    ]


async def test_delay_preserves_hundredth_millisecond_values_and_chain_summaries(world):
    actor = world.join("Editor", permissions={"item.edit.own"})
    item = make_teleporter(world.server, actor)
    world.server.item_service.add_item(item)
    state = await edit(world, actor, "item", item.id)
    state = await edit(
        world, actor, "item", item.id, "add", "add:delay", state["revision"]
    )
    for key, maximum in (("value", 1000), ("amount", 10)):
        row = next(row for row in state["rows"] if row["id"] == key)
        assert row["range"] == {"min": 0, "max": maximum, "step": 0.01}
        state = await edit(
            world, actor, "item", item.id, "0", f"{key}:set", state["revision"], value=0
        )
        boundary = await edit(
            world, actor, "item", item.id, "0", f"{key}:previous", state["revision"]
        )
        assert boundary["ok"] and boundary["message"] == "End of range."
        assert boundary["revision"] == state["revision"]
        state = await edit(
            world, actor, "item", item.id, "0", f"{key}:next", state["revision"]
        )
        expected = "0.01 milliseconds" + (" per square" if key == "amount" else "")
        assert (
            next(row for row in state["rows"] if row["id"] == key)["displayValue"]
            == expected
        )
    assert item.params["emitEffects"][0]["value"] == 0.001
    assert item.params["emitEffects"][0]["amount"] == 0.1
    voice = await edit(world, actor, "voice", voice=state["chain"])
    assert voice["rows"][0]["label"] == "1. Delay, Base delay, 0.01 milliseconds"
    state = await edit(world, actor, "item", item.id, "0", "bypass", state["revision"])
    state = await edit(world, actor, "item", item.id, "chain", token=state["revision"])
    assert (
        state["rows"][0]["label"]
        == "1. Delay, Base delay, 0.01 milliseconds, Delay per square, 0.01 milliseconds per square, bypassed"
    )


async def test_voice_shortcuts_preserve_fine_delay_and_existing_coarse_levels(world):
    actor = world.join("Speaker")
    for effect, initial in (("delay", 0.001), ("tremolo", 42.5)):
        state = await edit(
            world,
            actor,
            "voice",
            page="0",
            action="value:shortcutNext",
            voice=[{"effect": effect, "value": initial, "amount": 0, "bypass": False}],
        )
        assert state["ok"] and not state["message"]
        assert state["chain"][0]["value"] == initial + 5
        if effect == "delay":
            assert state["rows"][0]["displayValue"] == "50.01 milliseconds"
        state = await edit(
            world,
            actor,
            "voice",
            page="0",
            action="value:shortcutPrevious",
            voice=state["chain"],
        )
        assert state["ok"] and state["chain"][0]["value"] == initial


@pytest.mark.parametrize(
    "target,permission",
    [("platform", "world.platform.edit"), ("region", "world.structure.edit")],
)
async def test_environment_effects_use_shared_editor_and_recheck_revision_permission(
    world, target, permission
):
    actor = world.join("Builder", permissions={permission})
    if target == "platform":
        entity = world.server.platform_service.platforms["ground"]
    else:
        entity = NamedRegion(
            id="environment",
            name="Environment",
            startZ=0,
            endZ=0,
            startX=0,
            startY=0,
            endX=4,
            endY=4,
        )
        world.server.region_service.regions[entity.id] = entity
    projected = public_entity(world.server, entity)
    effects = next(
        row for row in projected.editor.fields if row["valueType"] == "effects"
    )
    assert effects["value"] == 0 and effects["displayValue"] == "0 effects"
    opened = await edit(world, actor, target, entity.id)
    assert opened["ok"]
    added = await edit(
        world, actor, target, entity.id, "add", "add:reverb", opened["revision"]
    )
    assert added["ok"] and entity.effects[0].effect == "reverb"
    stale = await edit(
        world, actor, target, entity.id, "0", "remove", opened["revision"]
    )
    assert stale["message"] == "Effects changed. Review and retry."
    assert len(entity.effects) == 1
    actor.permissions = set()
    denied = await edit(
        world, actor, target, entity.id, "0", "remove", added["revision"]
    )
    assert not denied["ok"] and len(entity.effects) == 1
    assert "no longer editable" in denied["message"]
