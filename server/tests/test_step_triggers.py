"""Step and range triggers follow committed movement through the indexed world events."""

from __future__ import annotations

import json

from app.acoustic_zones import client_position_packet
from app.item_rules import engine as engine_module

from .conftest import World
from .test_item_rules import chat, place, rule, say, step


async def relocate(world: World, actor, x: int, y: int, z: int | None = None) -> None:
    """Commit a position with no walking direction, as a teleport or cabin does."""
    await world.server.runtime_events.connected(actor)
    actor.x, actor.y = x, y
    if z is not None:
        actor.z = z
    await world.server.delivery.broadcast(client_position_packet(actor))
    await world.server.item_runtime.rules.settle()


async def placed(world: World, owner, x: int, y: int, z: int, rules: list):
    item = place(world, owner, rules=rules)
    item.x, item.y, item.z = x, y, z
    await world.server.item_runtime.broadcast_item(item)
    return item


async def test_a_relocation_fires_any_direction_step_triggers_only(world: World):
    walker = world.join("Walker", x=5, y=5)
    sided = rule([say("from the south")], when="stepped_on", rule_id="sided")
    sided["when"]["args"] = {"from": "south"}
    anyway = rule([say("arrived")], when="stepped_on", rule_id="any")
    await placed(world, walker, 20, 20, walker.z, [sided, anyway])
    world.transport.clear()

    await relocate(world, walker, 20, 20)
    assert chat(world, walker) == ["arrived"]
    await relocate(world, walker, 20, 19)
    await step(world, walker, 0, 1)
    assert chat(world, walker) == ["arrived", "from the south", "arrived"]


async def test_range_counts_the_nearest_point_on_another_floor(world: World):
    walker = world.join("Walker", x=20, y=20)
    floor = walker.z
    near = rule([say("near")], when="came_in_range", rule_id="near")
    near["when"]["args"] = {"squares": 3}
    away = rule([say("away")], when="left_range", rule_id="away")
    away["when"]["args"] = {"squares": 3}
    await placed(world, walker, 20, 20, floor, [near, away])
    await relocate(world, walker, 40, 40, floor + 10)
    world.transport.clear()

    await relocate(world, walker, 20, 20, floor + 2)  # two squares above it
    await relocate(world, walker, 20, 20, floor + 5)
    assert chat(world, walker) == ["near", "away"]


async def test_removed_and_held_items_stop_triggering(world: World):
    walker = world.join("Walker", x=20, y=19)
    gate = await placed(
        world, walker, 20, 20, walker.z, [rule([say("in")], when="stepped_on")]
    )
    gate.carrierId = walker.id
    await world.server.item_runtime.broadcast_item(gate)
    await step(world, walker, 0, 1)
    gate.carrierId = None
    await world.server.item_runtime.broadcast_item(gate)
    await world.server._handle_message(
        walker, json.dumps({"type": "item_delete", "itemId": gate.id})
    )
    assert gate.id not in world.server.items
    await step(world, walker, 0, -1)
    await step(world, walker, 0, 1)
    assert chat(world, walker) == []


async def test_a_step_checks_only_nearby_triggers(world: World, monkeypatch):
    walker = world.join("Walker", x=20, y=19)
    for index in range(300):
        await placed(
            world,
            walker,
            200 + index % 20,
            200 + index // 20,
            walker.z,
            [rule([say("far")], when="stepped_on", rule_id=f"far{index}")],
        )
    await placed(
        world, walker, 20, 20, walker.z, [rule([say("in")], when="stepped_on")]
    )
    checked = []
    real = engine_module.item_occupies_cell

    def counting(item, *cell):
        checked.append(item.id)
        return real(item, *cell)

    monkeypatch.setattr(engine_module, "item_occupies_cell", counting)
    world.transport.clear()
    await step(world, walker, 0, 1)
    assert chat(world, walker) == ["in"]
    assert len(set(checked)) <= 5


async def test_unrelated_item_updates_keep_rule_indexes_and_moves_rebuild_them(
    world: World,
):
    from app.item_rules.model import set_shown_variable

    walker = world.join("Walker", x=5, y=5)
    arrive = rule([say("arrived")], when="stepped_on", rule_id="arrive")
    item = await placed(world, walker, 20, 20, walker.z, [arrive])
    item.params["ruleVariables"] = [
        {"name": "count", "valueType": "number", "initial": 0, "shown": True}
    ]
    engine = world.server.item_runtime.rules
    await relocate(world, walker, 20, 20)
    engine._heard_candidates((20, 20, walker.z))
    built = (engine._step_index, engine._heard_index)
    assert None not in built

    # A busy shown variable rebroadcasts the item without touching either index.
    for value in range(5):
        set_shown_variable(item, "count", value)
        await world.server.item_runtime.broadcast_item(item)
    assert (engine._step_index, engine._heard_index) == built
    assert engine._step_index is built[0] and engine._heard_index is built[1]

    # Moving the item does, so steps match its new square.
    item.x, item.y = 30, 30
    await world.server.item_runtime.broadcast_item(item)
    assert engine._step_index is None
    world.transport.clear()
    await relocate(world, walker, 20, 21)
    await relocate(world, walker, 20, 20)
    await relocate(world, walker, 30, 30)
    assert chat(world, walker) == ["arrived"]

    # So does disabling the rule.
    item.params["rules"][0]["enabled"] = False
    await world.server.item_runtime.broadcast_item(item)
    await relocate(world, walker, 30, 31)
    await relocate(world, walker, 30, 30)
    assert chat(world, walker) == ["arrived"]
