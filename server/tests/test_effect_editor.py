"""Exercise effect controls using the same websocket operations as the browser."""

import json

from app.models import AmbianceRegion


async def edit(
    world, actor, target, key="", page="chain", action="", token="", voice=None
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
            }
        ),
    )
    return next(
        p
        for p in reversed(world.transport.packets_to(actor))
        if isinstance(p, dict) and p.get("type") == "effect_editor_result"
    )


async def test_item_effects_are_live_revision_bound_and_permission_checked(world):
    actor = world.join("Editor", permissions={"item.edit.own"})
    item = world.server.item_service.default_item(actor, "teleporter")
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
    accepted = await edit(
        world, actor, "item", item.id, "0", "amount:10", added["revision"]
    )
    assert accepted["rows"][1]["label"] == "Delay per square, 1 millisecond per square"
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
        floorZ=0,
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
            ("earlier", "1"),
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
