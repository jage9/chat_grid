"""Item rules: what players see when rules fire, and what the stored world keeps."""

from __future__ import annotations

import asyncio
import json

import pytest

from app.item_rules.model import validate_rules
from app.item_type_handlers import get_item_type_handler
from app.models import (
    BroadcastChatMessagePacket,
    ItemActionResultPacket,
    ItemActionsResultPacket,
    ItemUpsertPacket,
)
from app.world_readouts import _world_issues

from .conftest import World


def chat(world: World, client) -> list[str]:
    return [
        packet.message
        for packet in world.transport.packets_of_type(
            client, BroadcastChatMessagePacket
        )
    ]


def rule(actions, *, when="used", conditions=(), rule_id="r1", author=None):
    return {
        "id": rule_id,
        "when": {"kind": when},
        "conditions": list(conditions),
        "actions": list(actions),
        "authorId": author,
    }


def usable_rules(owner) -> list[dict]:
    """A Used rule that only answers its user, making a plain widget usable."""
    return validate_rules([rule([say("Used.", "actor")], author=owner.user_id)])


def say(text: str, who: str = "everyone", where: str = "nearby") -> dict:
    return {"kind": "say", "args": {"text": text, "who": who, "where": where}}


async def use(world: World, actor, item) -> ItemActionResultPacket:
    world.server.item_runtime.item_last_use_ms.clear()
    await world.server._handle_message(
        actor, json.dumps({"type": "item_use", "itemId": item.id})
    )
    await world.server.item_runtime.rules.settle()
    return world.transport.last_packet_of_type(actor, ItemActionResultPacket)


def place(world: World, actor, item_type="widget", **params):
    """Place an item; a widget starts without its Switch rule unless rules are given."""
    item = world.server.item_service.default_item(actor, item_type)
    params.setdefault("rules", [])
    for stored in params.get("rules", []):
        stored["authorId"] = stored["authorId"] or actor.user_id
    item.params.update(params)
    # Store rules as an edit would, so a firing matches its stored rule.
    item.params["rules"] = validate_rules(item.params["rules"])
    world.server.item_service.add_item(item)
    return item


async def test_used_rule_says_result_and_counts_without_changing_version(world: World):
    actor = world.join("Roller", x=20, y=20)
    nearby = world.join("Near", x=21, y=20)
    distant = world.join("Far", x=0, y=0)
    dice = place(
        world,
        actor,
        "widget",
        switchOnUse=False,
        useTextOthers="",
        ruleVariables=[{"name": "count", "valueType": "number", "initial": 0}],
        rules=[
            rule(
                [
                    {
                        "kind": "set_variable",
                        "args": {"name": "count", "operation": "add", "value": "1"},
                    },
                    say("{actor} used {item}, roll {var:count}"),
                ]
            )
        ],
    )
    version = dice.version
    world.transport.clear()

    await use(world, actor, dice)
    await use(world, actor, dice)

    assert chat(world, nearby) == [
        "Roller used widget, roll 1",
        "Roller used widget, roll 2",
    ]
    assert chat(world, actor) == chat(world, nearby)
    assert chat(world, distant) == []
    assert dice.version == version
    assert dice.ruleState["vars"] == {"count": 2}


async def test_conditions_run_in_order_and_once_per_visit_waits_for_actions(
    world: World, monkeypatch: pytest.MonkeyPatch
):
    actor = world.join("Visitor", x=20, y=20)
    rolls = iter([90, 10, 10])
    monkeypatch.setattr(
        "app.item_rules.kinds.conditions.random.randint", lambda *_: next(rolls)
    )
    greeter = place(
        world,
        actor,
        useTextSelf="",
        useTextOthers="",
        rules=[
            rule(
                [say("Welcome, {actor}.", "actor")],
                conditions=[
                    {"kind": "chance", "args": {"percent": 50}},
                    {"kind": "once_per_actor", "args": {"period": "visit"}},
                ],
            )
        ],
    )
    world.transport.clear()

    for _ in range(3):
        await use(world, actor, greeter)

    # The failed chance did not use up the visit; the second use greets once.
    assert chat(world, actor) == ["Welcome, Visitor."]


async def test_holding_a_tag_with_not(world: World):
    actor = world.join("Holder", x=20, y=20)
    key = place(world, actor, tags="key-red")
    key.carrierId = actor.id
    door = place(
        world,
        actor,
        useTextSelf="",
        useTextOthers="",
        rules=[
            rule(
                [say("Access granted.", "actor")],
                conditions=[
                    {"kind": "holding", "args": {"match": "tag", "value": "key-red"}}
                ],
                rule_id="yes",
            ),
            rule(
                [say("Access denied.", "actor")],
                conditions=[
                    {
                        "kind": "holding",
                        "args": {"match": "tag", "value": "key-red"},
                        "negate": True,
                    }
                ],
                rule_id="no",
            ),
        ],
    )
    world.transport.clear()
    await use(world, actor, door)
    key.carrierId = None
    await use(world, actor, door)

    assert chat(world, actor) == ["Access granted.", "Access denied."]


async def test_holding_the_chosen_item(world: World):
    actor = world.join("Holder", x=20, y=20)
    key, other = place(world, actor), place(world, actor)
    door = place(
        world,
        actor,
        rules=[
            rule(
                [say("Access granted.", "actor")],
                conditions=[
                    {"kind": "holding", "args": {"match": "item", "item": key.id}}
                ],
            )
        ],
    )
    other.carrierId = actor.id
    world.transport.clear()
    await use(world, actor, door)
    key.carrierId = actor.id
    await use(world, actor, door)

    assert chat(world, actor) == ["Access granted."]


async def test_is_owner_condition(world: World):
    owner = world.join("Owner", x=20, y=20)
    guest = world.join("Guest", x=20, y=20)
    item = place(
        world,
        owner,
        useTextSelf="",
        useTextOthers="",
        rules=[
            rule([say("Hello, owner.", "actor")], conditions=[{"kind": "is_owner"}])
        ],
    )
    world.transport.clear()
    await use(world, guest, item)
    await use(world, owner, item)
    assert chat(world, guest) == []
    assert chat(world, owner) == ["Hello, owner."]


async def test_unknown_kind_keeps_data_skips_rule_and_reports_issue(world: World):
    actor = world.join("Builder", x=20, y=20)
    stored = rule([say("never")], when="phrase", rule_id="later")
    item = place(
        world, actor, title="Bell", rules=[stored, rule([say("ding", "actor")])]
    )
    item.title = "Bell"
    world.transport.clear()

    await use(world, actor, item)

    assert chat(world, actor)[-1] == "ding"
    assert item.params["rules"][0]["when"] == {"kind": "phrase"}
    assert item.params["rules"][0]["actions"] == stored["actions"]
    assert any(
        "Bell" in issue and "phrase" in issue for issue in _world_issues(world.server)
    )


def test_rules_and_variables_are_validated(world: World):
    actor = world.join("Builder")
    item = world.server.item_service.default_item(actor, "widget")
    handler = get_item_type_handler("widget")

    def validate(**params):
        return handler.validate_update(item, {**item.params, **params})

    with pytest.raises(ValueError):
        validate(rules=[rule([{"kind": "say", "args": {"text": "x" * 1000}}])])
    with pytest.raises(ValueError):
        validate(
            rules=[
                rule(
                    [say("hi")], conditions=[{"kind": "chance", "args": {"percent": 0}}]
                )
            ]
        )
    with pytest.raises(ValueError):
        validate(rules=[rule([say("hi")], rule_id=str(i)) for i in range(51)])
    with pytest.raises(ValueError):
        validate(ruleVariables=[{"name": "count", "valueType": "shape", "initial": 0}])
    with pytest.raises(ValueError):
        validate(tags="Bad Tag!")
    accepted = validate(tags="Key-Red, ticket, key-red", description="A brass bell.")
    assert accepted["tags"] == "key-red, ticket"
    assert accepted["description"] == "A brass bell."


async def test_rule_state_is_saved_but_never_sent(world: World):
    actor = world.join("Counter", x=20, y=20)
    item = place(
        world,
        actor,
        ruleVariables=[{"name": "count", "valueType": "number", "initial": 0}],
        rules=[
            rule(
                [
                    {
                        "kind": "set_variable",
                        "args": {"name": "count", "operation": "add", "value": "1"},
                    }
                ]
            )
        ],
    )
    world.transport.clear()
    await use(world, actor, item)

    records = world.server.item_service.dump_state()
    assert isinstance(records, list)
    saved = next(entry for entry in records if entry["id"] == item.id)
    assert saved["ruleState"]["vars"] == {"count": 1}
    for packet in world.transport.packets_of_type(actor, ItemUpsertPacket):
        assert "ruleState" not in packet.model_dump_json()

    world.server.item_service.restore_state(world.server.item_service.dump_state())
    assert world.server.items[item.id].ruleState["vars"] == {"count": 1}


async def test_duplicate_copies_rules_to_the_copier_with_fresh_state(world: World):
    owner = world.join("Owner", x=20, y=20)
    item = place(
        world,
        owner,
        ruleVariables=[{"name": "count", "valueType": "number", "initial": 0}],
        rules=[rule([say("hi")]), rule([say("preset")], rule_id="p", author="preset")],
    )
    item.ruleState = {"vars": {"count": 5}}
    builder = world.join("Builder", x=21, y=20)
    plain = world.join("Plain", x=21, y=20, permissions={"item.create", "item.use"})

    async def duplicate(client):
        await world.server._handle_message(
            client, json.dumps({"type": "item_duplicate", "itemId": item.id})
        )
        result = world.transport.last_packet_of_type(client, ItemActionResultPacket)
        return result, world.server.items[result.itemId]

    result, copy = await duplicate(builder)
    assert copy.params["rules"][0]["authorId"] == builder.user_id
    assert copy.ruleState == {}
    assert copy.params["rules"][1]["authorId"] == "preset"
    result, copy = await duplicate(plain)
    # A preset rule runs without an author, so it comes along.
    assert [entry["id"] for entry in copy.params["rules"]] == ["p"]
    assert result.message.endswith("Its rules were not copied.")


def test_registry_rejects_duplicate_kinds_missing_handlers_and_bad_fields():
    from app.item_rules.registry import RULE_KINDS, RuleKind, collect_kinds

    say_kind = RULE_KINDS["say"]
    with pytest.raises(ValueError, match="Duplicate"):
        collect_kinds([say_kind, say_kind])
    with pytest.raises(ValueError, match="no handler"):
        collect_kinds([RuleKind("x", "action", "X", "help", lambda _a: "x")])
    with pytest.raises(ValueError):
        collect_kinds(
            [
                RuleKind(
                    "y",
                    "condition",
                    "Y",
                    "help",
                    lambda _a: "y",
                    fields=({"id": "n", "valueType": "number", "default": "nope"},),
                    check=lambda _c, _a: True,
                )
            ]
        )


async def test_field_edits_cannot_write_rules(world: World):
    owner = world.join("Owner", x=20, y=20)
    item = place(world, owner)
    before = item.version
    await world.server._handle_message(
        owner,
        json.dumps(
            dict(
                type="item_update",
                itemId=item.id,
                requestId="r",
                fieldEdit=dict(
                    field="rules",
                    operation="set",
                    value=[rule([say("hi")])],
                    expectedVersion=before,
                ),
            )
        ),
    )
    denied = world.transport.last_packet_of_type(owner, ItemActionResultPacket)
    assert not denied.ok
    assert item.params["rules"] == [] and item.version == before


async def test_watcher_sees_trace_and_rules_of_authors_without_permission_skip(
    world: World,
):
    owner = world.join("Owner", x=20, y=20)
    item = place(
        world,
        owner,
        rules=[
            rule([say("ghost")], rule_id="a", author="gone-user"),
            rule(
                [say("ring")],
                rule_id="b",
                conditions=[{"kind": "is_owner", "negate": True}],
            ),
            rule([say("hello", who="actor")], rule_id="c"),
        ],
    )
    item.title = "Bell"
    owner.rule_watch = item.id
    await use(world, owner, item)

    lines = chat(world, owner)
    assert "ghost" not in lines and "ring" not in lines and "hello" in lines
    assert (
        "Rules, Bell, rule 1: Skipped: the rule's author can no longer edit rules."
        in lines
    )
    assert (
        "Rules, Bell, rule 2: Stopped at not the person owns this item: failed."
        in lines
    )
    assert "Rules, Bell, rule 3: say to actor: hello: done." in lines

    assert owner.permissions is not None
    owner.permissions.discard("item.rules")
    world.transport.clear()
    await use(world, owner, item)
    assert not any(line.startswith("Rules,") for line in chat(world, owner))
    assert "hello" not in chat(world, owner)


async def test_rule_removed_while_an_earlier_rule_runs_does_not_run(
    world: World, monkeypatch
):
    owner = world.join("Owner", x=20, y=20)
    item = place(
        world,
        owner,
        rules=[
            rule([say("first")], rule_id="a"),
            rule([say("second", who="actor")], rule_id="b"),
        ],
    )
    runtime = world.server.item_runtime
    original = runtime.send_item_text

    async def edit_while_sending(target, message, **kwargs):
        # Another author's save lands while this delivery yields.
        target.params["rules"] = target.params["rules"][:1]
        await original(target, message, **kwargs)

    monkeypatch.setattr(runtime, "send_item_text", edit_while_sending)
    await use(world, owner, item)
    lines = chat(world, owner)
    assert "first" in lines and "second" not in lines


def test_list_variable_options_accept_quoted_text():
    from app.item_rules.model import validate_variables

    [declaration] = validate_variables(
        [{"name": "mood", "valueType": "list", "options": 'calm, "wary, alert"'}]
    )
    assert declaration["options"] == ["calm", "wary, alert"]
    assert declaration["initial"] == "calm"


async def _hold_first_say(world: World, monkeypatch) -> asyncio.Event:
    """Make the first nearby say wait until the returned event is set."""
    runtime = world.server.item_runtime
    original = runtime.send_item_text
    release = asyncio.Event()
    held = False

    async def slow(target, message, **kwargs):
        nonlocal held
        if not held and kwargs.get("scope"):
            held = True
            await release.wait()
        await original(target, message, **kwargs)

    monkeypatch.setattr(runtime, "send_item_text", slow)
    return release


async def test_deleting_or_restoring_stops_a_running_firing(world: World, monkeypatch):
    owner = world.join("Owner", x=20, y=20)
    runtime = world.server.item_runtime
    for stop in ("delete", "restore"):
        item = place(
            world,
            owner,
            rules=[rule([say("first"), say("after", who="actor")], rule_id=stop)],
        )
        release = await _hold_first_say(world, monkeypatch)
        world.transport.clear()
        world.server.item_runtime.item_last_use_ms.clear()
        await world.server._handle_message(
            owner, json.dumps({"type": "item_use", "itemId": item.id})
        )
        await asyncio.sleep(0)
        if stop == "delete":
            await world.server._handle_message(
                owner, json.dumps({"type": "item_delete", "itemId": item.id})
            )
        else:
            await runtime.shutdown()
        release.set()
        await runtime.rules.settle()
        assert "after" not in chat(world, owner)
        assert not runtime.rules._cooldowns
        monkeypatch.undo()
        if stop == "restore":
            await runtime.start()


async def test_overlapping_firings_share_once_per_person_memory(
    world: World, monkeypatch
):
    owner = world.join("Owner", x=20, y=20)
    item = place(
        world,
        owner,
        rules=[
            rule(
                [say("hi")],
                conditions=[{"kind": "once_per_actor", "args": {"period": "visit"}}],
            )
        ],
    )
    release = await _hold_first_say(world, monkeypatch)
    world.transport.clear()
    runtime = world.server.item_runtime
    for _ in range(2):
        runtime.item_last_use_ms.clear()
        runtime.rules.fire("used", item, owner)
    await asyncio.sleep(0)
    release.set()
    await runtime.rules.settle()
    assert chat(world, owner).count("hi") == 1


async def test_watching_needs_edit_rights_on_this_item(world: World):
    owner = world.join("Owner", x=20, y=20)
    item = place(world, owner, rules=[rule([say("ding")])])
    other = world.join("Other", x=20, y=20, permissions={"item.rules", "item.use"})
    other.rule_watch = item.id
    await use(world, owner, item)
    assert not any(line.startswith("Rules,") for line in chat(world, other))


async def test_stored_value_of_a_changed_declaration_falls_back_to_its_start(
    world: World,
):
    owner = world.join("Owner", x=20, y=20)
    item = place(
        world,
        owner,
        ruleVariables=[
            {
                "name": "mood",
                "valueType": "list",
                "options": ["calm"],
                "initial": "calm",
            }
        ],
    )
    item.ruleState = {"vars": {"mood": "angry"}}
    assert world.server.item_runtime.rules.variables(item) == {"mood": "calm"}


async def test_cooldown_starts_only_when_conditions_pass(world: World, monkeypatch):
    actor = world.join("Visitor", x=20, y=20)
    rolls = iter([90, 10, 10])
    monkeypatch.setattr(
        "app.item_rules.kinds.conditions.random.randint", lambda *_: next(rolls)
    )
    stored = rule(
        [say("lucky", "actor")],
        conditions=[{"kind": "chance", "args": {"percent": 50}}],
    )
    stored["cooldownMs"] = 60_000
    item = place(world, actor, useTextSelf="", useTextOthers="", rules=[stored])
    world.transport.clear()
    for _ in range(3):
        await use(world, actor, item)
    # The failed roll left no cooldown; the next roll ran and started one.
    assert chat(world, actor) == ["lucky"]


async def test_an_actor_who_leaves_mid_firing_gets_nothing_and_others_still_hear(
    world: World, monkeypatch
):
    owner = world.join("Owner", x=20, y=20)
    visitor = world.join("Visitor", x=20, y=20)
    item = place(
        world, owner, rules=[rule([say("first"), say("bye", "actor"), say("last")])]
    )
    release = await _hold_first_say(world, monkeypatch)
    world.transport.clear()
    world.server.item_runtime.rules.fire("used", item, visitor)
    await asyncio.sleep(0)
    async with world.server._world_gate.operation():
        await world.server._disconnect_client(visitor)
    release.set()
    await world.server.item_runtime.rules.settle()
    assert "bye" not in chat(world, visitor)
    assert "last" in chat(world, owner)


async def test_an_edited_or_disabled_rule_stops_its_running_firing(
    world: World, monkeypatch
):
    owner = world.join("Owner", x=20, y=20)
    for change in ("edit", "disable"):
        item = place(world, owner, rules=[rule([say("first"), say("old", "actor")])])
        release = await _hold_first_say(world, monkeypatch)
        world.transport.clear()
        world.server.item_runtime.rules.fire("used", item, owner)
        await asyncio.sleep(0)
        replaced = dict(item.params["rules"][0])
        if change == "edit":
            replaced["actions"] = [say("new", "actor")]
        else:
            replaced["enabled"] = False
        item.params = {**item.params, "rules": [replaced]}
        release.set()
        await world.server.item_runtime.rules.settle()
        assert "old" not in chat(world, owner)
        monkeypatch.undo()


async def test_rules_stopped_by_conditions_do_not_use_the_firing_budget(
    world: World,
):
    owner = world.join("Owner", x=20, y=20)
    blocked = [
        rule(
            [say("never")],
            rule_id=f"no{n}",
            conditions=[{"kind": "is_owner", "negate": True}],
        )
        for n in range(12)
    ]
    item = place(
        world,
        owner,
        rules=[*blocked, rule([say("{description}", "actor")], rule_id="yes")],
        description="A brass bell.",
    )
    world.transport.clear()
    await use(world, owner, item)
    assert "A brass bell." in chat(world, owner)


async def test_a_firing_waits_for_a_restore_holding_the_world_gate(world: World):
    owner = world.join("Owner", x=20, y=20)
    item = place(world, owner, rules=[rule([say("ding", "actor")])])
    world.transport.clear()
    runtime = world.server.item_runtime
    async with world.server._world_gate.operation(exclusive=True):
        runtime.rules.fire("used", item, owner)
        for _ in range(5):
            await asyncio.sleep(0)
        assert "ding" not in chat(world, owner)
    await runtime.rules.settle()
    assert "ding" in chat(world, owner)


async def step(world: World, actor, dx: int, dy: int = 0) -> None:
    # Admission records where a walker starts, so its first step has an origin.
    await world.server.runtime_events.connected(actor)
    actor.next_movement_at_ms = 0
    actor.last_movement_at_ms = None
    await world.server._handle_message(
        actor, json.dumps({"type": "move", "dx": dx, "dy": dy})
    )
    await world.server.item_runtime.rules.settle()


async def test_turnstile_runs_only_for_people_entering_from_one_side(world: World):
    # North is +y. The turnstile sits at (20, 20); its entrance is the south side.
    walker = world.join("Walker", x=20, y=19)
    gate = place(
        world,
        walker,
        rules=[
            rule([say("{actor} enters.")], when="stepped_on", rule_id="in"),
            rule([say("{actor} leaves.")], when="stepped_off", rule_id="out"),
        ],
    )
    gate.x, gate.y, gate.z = 20, 20, walker.z
    gate.params["rules"][0]["when"]["args"] = {"from": "south"}
    gate.params["rules"][1]["when"]["args"] = {"toward": "north"}
    world.transport.clear()

    await step(world, walker, 0, 1)  # in from the south
    await step(world, walker, 0, 1)  # out toward the north
    await step(world, walker, 0, -1)  # back in from the north: no entry
    await step(world, walker, 0, -1)  # out toward the south: no exit
    await step(world, walker, -1, 0)
    await step(world, walker, 1, 1)  # diagonally in from the southwest
    assert chat(world, walker) == [
        "Walker enters.",
        "Walker leaves.",
        "Walker enters.",
    ]


async def test_range_triggers_run_once_on_entering_and_leaving(world: World):
    # North is +y. The bell sits at (20, 20); the walker starts 6 squares south.
    walker = world.join("Walker", x=20, y=14)
    bell = place(
        world,
        walker,
        rules=[
            rule([say("{actor} comes near.")], when="came_in_range", rule_id="in"),
            rule([say("{actor} goes away.")], when="left_range", rule_id="out"),
        ],
    )
    bell.x, bell.y, bell.z = 20, 20, walker.z
    for stored in bell.params["rules"]:
        stored["when"]["args"] = {"squares": 3}
    world.transport.clear()

    await step(world, walker, 0, 1)  # 5 away
    await step(world, walker, 0, 1)  # 4 away
    await step(world, walker, 0, 1)  # 3 away: in range
    await step(world, walker, 0, 1)  # 2 away: still in range
    await step(world, walker, 0, -1)  # 3 away
    await step(world, walker, 0, -1)  # 4 away: out of range
    await step(world, walker, 1, 1)  # diagonally to (21, 17): about 3.2 away
    await step(world, walker, -1, 0)  # (20, 17): 3 away, in range again
    assert chat(world, walker) == [
        "Walker comes near.",
        "Walker goes away.",
        "Walker comes near.",
    ]


async def test_wait_lets_go_of_the_world_gate_and_stops_after_an_edit(world: World):
    owner = world.join("Owner", x=20, y=20)
    engine = world.server.item_runtime.rules
    waiting = asyncio.Event()
    resume = asyncio.Event()

    async def held_sleep(_seconds: float) -> None:
        waiting.set()
        await resume.wait()

    engine.sleep = held_sleep
    wait = {"kind": "wait", "args": {"seconds": 2}}
    item = place(
        world, owner, rules=[rule([say("Ding."), wait, say("Dong.")], rule_id="bell")]
    )
    world.transport.clear()
    world.server.item_runtime.item_last_use_ms.clear()
    await world.server._handle_message(
        owner, json.dumps({"type": "item_use", "itemId": item.id})
    )
    await asyncio.wait_for(waiting.wait(), 1)
    # A restore can take the gate while the rule waits.
    async with asyncio.timeout(1):
        async with world.server._world_gate.operation(exclusive=True):
            pass
    resume.set()
    await engine.settle()
    assert chat(world, owner)[-2:] == ["Ding.", "Dong."]

    # Editing the rule during the wait stops the rest of it.
    waiting.clear()
    resume.clear()
    world.transport.clear()
    world.server.item_runtime.item_last_use_ms.clear()
    await world.server._handle_message(
        owner, json.dumps({"type": "item_use", "itemId": item.id})
    )
    await asyncio.wait_for(waiting.wait(), 1)
    item.params["rules"] = [rule([say("Ding.")], rule_id="bell", author=owner.user_id)]
    resume.set()
    await engine.settle()
    assert "Dong." not in chat(world, owner)


async def test_pick_random_and_roll_set_the_result(world: World, monkeypatch):
    from app.item_rules.kinds import actions

    owner = world.join("Owner", x=20, y=20)
    monkeypatch.setattr(actions.random, "choice", lambda choices: choices[-1])
    monkeypatch.setattr(actions.random, "randint", lambda low, high: high)
    pick = {"kind": "pick_random", "args": {"choices": "red, , {var:more}"}}
    roll = {"kind": "roll", "args": {"count": "2", "sides": "6"}}
    item = place(
        world,
        owner,
        useTextOthers="",
        ruleVariables=[{"name": "more", "valueType": "text", "initial": "green, blue"}],
        rules=[rule([pick, say("Picked {result}."), roll, say("Rolled {result}.")])],
    )
    world.transport.clear()
    await use(world, owner, item)
    assert chat(world, owner)[-2:] == ["Picked blue.", "Rolled 6, 6 (total 12)."]


async def test_switch_setting_changes_the_item_like_an_edit(world: World):
    owner = world.join("Owner", x=20, y=20)
    flip = {"kind": "switch_setting", "args": {"setting": "enabled", "state": "flip"}}
    off = {"kind": "switch_setting", "args": {"setting": "enabled", "state": "off"}}
    item = place(
        world, owner, enabled=True, useTextOthers="", rules=[rule([flip, off, flip])]
    )
    before_version = item.version
    world.transport.clear()
    await use(world, owner, item)
    # The rule flips it off, forces it off, then flips it back on.
    assert item.params["enabled"] is True
    assert item.version > before_version
    upserts = world.transport.packets_of_type(owner, ItemUpsertPacket)
    assert upserts and upserts[-1].item.params["enabled"] is True

    # A setting the item no longer offers is left alone.
    broken = {"kind": "switch_setting", "args": {"setting": "title", "state": "on"}}
    item.params["rules"] = [rule([broken], author=owner.user_id)]
    await use(world, owner, item)
    assert item.title != "True"


async def test_rule_changes_to_a_shown_variable_reach_watchers_without_a_new_version(
    world: World,
):
    from app.models import ItemUpsertPacket

    from .test_item_rules_editor import Editor

    owner = world.join("Owner", x=20, y=20)
    watcher = world.join("Watcher", x=40, y=40)
    counter = place(
        world,
        owner,
        ruleVariables=[
            {"name": "count", "valueType": "number", "initial": 0, "shown": True},
            {"name": "hidden", "valueType": "number", "initial": 0},
        ],
        rules=[
            rule(
                [
                    {
                        "kind": "set_variable",
                        "args": {"name": "count", "operation": "add", "value": "1"},
                    },
                    {"kind": "wait", "args": {"seconds": 5}},
                ]
            )
        ],
    )
    version = counter.version

    def watched() -> list:
        return [
            next(
                f["value"]
                for f in packet.item.editorFields or []
                if f["id"] == "var:count"
            )
            for packet in world.transport.packets_of_type(watcher, ItemUpsertPacket)
            if packet.item.id == counter.id
        ]

    world.transport.clear()
    await world.server._handle_message(
        owner, json.dumps({"type": "item_use", "itemId": counter.id})
    )
    # Visible before the firing's Wait ends, with the authored version unchanged.
    for _ in range(5):
        await asyncio.sleep(0)
    assert watched() == [1]
    assert counter.version == version

    world.transport.clear()
    editor = Editor(world, owner, counter)
    await editor.variables()
    await editor.choose("Reset")
    assert watched() == [0]
    assert counter.version == version


async def test_a_firing_reports_actions_that_did_nothing_and_carries_on(world: World):
    actor = world.join("Roller", x=20, y=20)
    item = place(
        world,
        actor,
        ruleVariables=[
            {"name": "count", "valueType": "number", "initial": 0},
            {"name": "big", "valueType": "text", "initial": "inf"},
        ],
        rules=[
            rule(
                [
                    {
                        "kind": "set_variable",
                        "args": {"name": "count", "operation": "set", "value": "abc"},
                    },
                    {"kind": "roll", "args": {"count": "{var:big}", "sides": "6"}},
                    {"kind": "pick_random", "args": {"choices": " , "}},
                    say("after", "actor"),
                ]
            )
        ],
    )
    stored = item.params["rules"][0]
    world.transport.clear()
    trace = await world.server.item_runtime.rules.run_rule(item, stored, actor)
    outcomes = [line.rsplit(": ", 1)[1] for line in trace]
    assert outcomes == [
        "skipped, count needs a number.",
        "skipped, the count is not a number.",
        "skipped, there are no choices.",
        "done.",
    ]
    assert item.ruleState.get("vars", {}).get("count", 0) == 0
    assert chat(world, actor) == ["after"]


async def test_carry_triggers_fire_once_per_accepted_transition(world: World):
    server = world.server
    perms = {"item.pickup_drop.any", "item.rules"}
    giver = world.join("Giver", x=5, y=6, user_id="1", permissions=perms)
    taker = world.join(
        "Taker", x=8, y=9, user_id="2", username="taker", permissions=perms
    )
    box = place(
        world,
        giver,
        rules=[
            rule([say("{actor} picked up {item}")], when="picked_up", rule_id="p"),
            rule([say("{actor} dropped {item}")], when="dropped", rule_id="d"),
            rule(
                [say("{actor} handed {item} to {recipient}")],
                when="handed",
                rule_id="h",
            ),
        ],
    )
    box.x, box.y = giver.x, giver.y
    world.transport.clear()

    async def send(client, packet_type, **fields):
        await server._handle_message(
            client, json.dumps({"type": packet_type, "itemId": box.id, **fields})
        )
        await server.item_runtime.rules.settle()

    await send(giver, "item_pickup")
    await send(giver, "item_pickup")  # already held: no change, fires nothing
    await send(giver, "move", dx=1, dy=0)  # carried movement fires nothing
    await send(giver, "item_hand", targetUserId="2")
    await send(taker, "item_drop")
    await send(taker, "item_pickup")
    # Disconnect drops are not a player's action and fire nothing.
    await server.item_runtime.finish_client_disconnect(
        taker, await server.item_runtime.release_carried_items(taker)
    )
    await server.item_runtime.rules.settle()
    assert box.carrierId is None
    # A full hand refuses the pickup and fires nothing.
    server.max_carried_items = 1
    held = place(world, giver)
    held.carrierId = giver.id
    box.x, box.y, box.z = giver.x, giver.y, giver.z
    await send(giver, "item_pickup")
    assert box.carrierId is None

    rule_lines = [line for line in chat(world, giver) if "(" not in line]
    assert rule_lines == [
        "Giver picked up widget",
        "Giver handed widget to taker",
        "Taker dropped widget",
        "Taker picked up widget",
    ]


def named(label: str, text: str, rule_id: str) -> dict:
    stored = rule([say(text)], when="named_action", rule_id=rule_id)
    stored["when"]["args"] = {"label": label, "tooltip": f"{label} it."}
    return stored


async def test_named_actions_are_offered_nearby_and_fire_only_their_rule(world: World):
    server = world.server
    owner = world.join("Owner", x=20, y=20)
    far = world.join("Far", x=0, y=0)
    cat = place(
        world,
        owner,
        rules=[
            rule([say("Used.")]),
            named("Pet", "{actor} pets {item}", "pet"),
            named("Knock", "{actor} knocks", "knock"),
            named("Pet", "duplicate", "pet2"),
        ],
    )

    revisions: dict[str, int] = {}

    async def offered(client) -> list[tuple[str, str]]:
        await server._handle_message(
            client,
            json.dumps({"type": "item_actions", "requestId": "q", "nearby": True}),
        )
        result = world.transport.last_packet_of_type(client, ItemActionsResultPacket)
        rows = [a for a in result.items.get(cat.id, []) if a.id.startswith("rule:")]
        revisions.update({a.id[5:]: a.expectedRevision or 0 for a in rows})
        return [(a.id, a.label) for a in rows]

    async def choose(client, rule_id: str) -> ItemActionResultPacket:
        await server._handle_message(
            client,
            json.dumps(
                {
                    "type": "item_named_action",
                    "itemId": cat.id,
                    "ruleId": rule_id,
                    "expectedRevision": revisions.get(rule_id, 1),
                }
            ),
        )
        await server.item_runtime.rules.settle()
        return world.transport.last_packet_of_type(client, ItemActionResultPacket)

    assert await offered(owner) == [
        ("rule:pet", "Pet"),
        ("rule:knock", "Knock"),
        ("rule:pet2", "Pet"),
    ]
    assert await offered(far) == []
    issue = "widget, rule 4: another named action is also called Pet."
    assert issue in _world_issues(server)
    world.transport.clear()

    assert (await choose(owner, "pet")).ok
    assert chat(world, owner) == ["Owner pets widget"]  # not Used, not Knock
    # A rule edited after the menu opened is refused rather than run as changed.
    cat.params["rules"][1]["actions"][0]["args"]["text"] = "{actor} pokes {item}"
    stale = await choose(owner, "pet")
    assert not stale.ok
    assert stale.message == "This item action has changed. Open the menu again."
    await offered(owner)
    assert (await choose(owner, "pet")).ok
    assert chat(world, owner) == ["Owner pets widget", "Owner pokes widget"]
    world.transport.clear()
    # Remote, unauthorized, Used-only and stale choices are refused.
    assert not (await choose(far, "pet")).ok
    assert not (await choose(owner, "r1")).ok
    granted = set(owner.permissions or ())
    owner.permissions = granted - {"item.use"}
    assert not (await choose(owner, "knock")).ok
    owner.permissions = granted
    cat.params["rules"][2]["enabled"] = False
    assert not (await choose(owner, "knock")).ok
    del cat.params["rules"][1]
    assert not (await choose(owner, "pet")).ok
    # Someone else's held item offers nothing.
    cat.carrierId = far.id
    assert await offered(owner) == []
    assert chat(world, owner) == []


@pytest.mark.parametrize(
    "low, high", [(-8, -2), (-3, 4), (0, 0), (-1_000_000, 1_000_000)]
)
@pytest.mark.parametrize("variables", [False, True])
async def test_random_number_signed_bounds(
    world: World, monkeypatch, low, high, variables
):
    owner = world.join("Owner")
    ends = iter([0, 1])
    monkeypatch.setattr(
        "app.item_rules.kinds.actions.random.randint",
        lambda low, high: (low, high)[next(ends)],
    )
    item = place(
        world,
        owner,
        ruleVariables=[
            {"name": "low", "valueType": "number", "initial": low},
            {"name": "high", "valueType": "number", "initial": high},
        ],
        rules=[
            rule(
                [
                    {
                        "kind": "roll",
                        "args": {
                            "count": 2,
                            "minimum": "{var:low}" if variables else low,
                            "sides": "{var:high}" if variables else high,
                        },
                    },
                    say("{result}", "actor"),
                ]
            )
        ],
    )
    await use(world, owner, item)
    assert chat(world, owner) == [f"{low}, {high} (total {low + high})"]
    args = item.params["rules"][0]["actions"][0]["args"]
    assert args["minimum"] == ("{var:low}" if variables else low)
    assert args["sides"] == ("{var:high}" if variables else high)


async def test_random_number_refuses_reversed_negative_bounds(world: World):
    owner = world.join("Owner")
    item = place(
        world,
        owner,
        rules=[
            rule(
                [
                    {"kind": "roll", "args": {"minimum": -2, "sides": -8}},
                ]
            )
        ],
    )
    trace = await world.server.item_runtime.rules.run_rule(
        item, item.params["rules"][0], owner
    )
    assert trace[0].endswith("skipped, the minimum -2 is above the maximum -8.")


async def test_random_number_honors_bounds_and_old_dice_actions(world: World):
    owner = world.join("Owner", x=20, y=20)

    def numbers(**args) -> dict:
        return {"kind": "roll", "args": args}

    item = place(
        world,
        owner,
        ruleVariables=[{"name": "top", "valueType": "number", "initial": 1000000}],
        rules=[
            rule(
                [numbers(count="1", minimum="7", sides="7"), say("{result}", "actor")]
            ),
            rule(
                [
                    numbers(count="100", minimum="999990", sides="{var:top}"),
                    say("{result}", "actor"),
                ],
                rule_id="many",
            ),
            # Saved before Minimum existed: still 1 to sides.
            rule(
                [numbers(count="3", sides="2"), say("{result}", "actor")], rule_id="old"
            ),
            rule(
                [numbers(count="1", minimum="9", sides="3"), say("no", "actor")],
                rule_id="bad",
            ),
        ],
    )
    engine = world.server.item_runtime.rules
    world.transport.clear()
    for stored in item.params["rules"]:
        trace = await engine.run_rule(item, stored, owner)
    assert trace[0].endswith("skipped, the minimum 9 is above the maximum 3.")
    equal, many, old, bad = chat(world, owner)
    assert (equal, bad) == ("7", "no")
    rolled = [int(n) for n in many.split(" (")[0].split(", ")]
    assert len(rolled) == 100 and all(999990 <= n <= 1000000 for n in rolled)
    assert all(n in (1, 2) for n in map(int, old.split(" (")[0].split(", ")))


async def test_pick_modes_keep_their_own_place_and_lists_step_with_next(world: World):
    owner = world.join("Owner", x=20, y=20)

    def pick(mode: str, choices: str = "a, b, c") -> dict:
        return {"kind": "pick_random", "args": {"mode": mode, "choices": choices}}

    item = place(
        world,
        owner,
        ruleVariables=[
            {
                "name": "mood",
                "valueType": "list",
                "options": ["calm", "busy", "tired"],
                "initial": "calm",
                "shown": True,
            }
        ],
        rules=[
            rule(
                [
                    pick("sequential"),
                    say("{result}", "actor"),
                    pick("shuffle"),
                    say("{result}", "actor"),
                ]
            ),
            rule(
                [
                    {
                        "kind": "set_variable",
                        "args": {"name": "mood", "operation": "next"},
                    }
                ],
                rule_id="next",
            ),
            rule(
                [
                    {
                        "kind": "set_variable",
                        "args": {"name": "mood", "operation": "previous"},
                    }
                ],
                rule_id="back",
            ),
        ],
    )
    engine = world.server.item_runtime.rules
    first, step, back = item.params["rules"]
    world.transport.clear()
    for _ in range(6):
        await engine.run_rule(item, first, owner)
    lines = chat(world, owner)
    sequential, shuffled = lines[0::2], lines[1::2]
    assert sequential == ["a", "b", "c", "a", "b", "c"]
    # Each shuffle round uses every choice once.
    assert sorted(shuffled[:3]) == sorted(shuffled[3:]) == ["a", "b", "c"]

    # Changed choices start over.
    first["actions"][0]["args"]["choices"] = "x, y"
    world.transport.clear()
    await engine.run_rule(item, first, owner)
    assert chat(world, owner)[0] == "x"
    item.params["rules"] = [step, back]
    await engine.run_rule(item, step, owner)
    assert engine.variables(item)["mood"] == "busy"
    await engine.run_rule(item, back, owner)
    await engine.run_rule(item, back, owner)
    assert engine.variables(item)["mood"] == "tired"  # wraps backwards


def heard(
    where: str,
    match: str = "any",
    text: str = "",
    case: bool = False,
    *,
    rule_id: str,
    line: str,
) -> dict:
    stored = rule([say(line, "actor")], when="heard", rule_id=rule_id)
    stored["when"]["args"] = {
        "where": where,
        "match": match,
        "text": text,
        "case_sensitive": case,
    }
    return stored


async def test_heard_fires_once_per_public_line_where_the_item_hears_it(world: World):
    server = world.server
    talker = world.join("Talker", x=20, y=20)
    upstairs = world.join("Up", x=20, y=20, z=40)
    far = world.join("Far", x=200, y=200)
    holder = world.join("Holder", x=60, y=60)
    place(world, talker, rules=[heard("square", rule_id="s", line="mat: {message}")])
    bell = place(
        world,
        talker,
        emitRange=6,
        rules=[
            heard(
                "nearby",
                "contains",
                "HELLO",
                rule_id="n",
                line="bell: {actor} said {message}",
            )
        ],
    )
    bell.x = 25
    beacon = place(
        world,
        talker,
        rules=[heard("grid", "equals", "Ping", True, rule_id="g", line="beacon")],
    )
    beacon.x, beacon.y = 0, 0
    pocket = place(world, holder, rules=[heard("square", rule_id="p", line="pocket")])
    blank = place(
        world, holder, rules=[heard("grid", "contains", rule_id="b", line="blank")]
    )
    blank.title = "Blank"
    pocket.carrierId = holder.id
    server.item_runtime.rules.items_changed()
    world.transport.clear()

    async def speak(client, message: str, **fields) -> None:
        await server._handle_message(
            client,
            json.dumps(
                {"type": "chat_submit", "requestId": "c", "message": message, **fields}
            ),
        )
        await server.item_runtime.rules.settle()

    def heard_by(client) -> list[str]:
        return [
            line
            for line in chat(world, client)
            if line.split(":")[0] in {"mat", "bell", "beacon", "pocket"}
        ]

    await speak(talker, "hello there")  # on the mat, 5 squares from the bell
    await speak(upstairs, "hello again")  # another floor: neither hears
    await speak(far, "Ping")  # only the grid-wide beacon
    await speak(far, "ping")  # case-sensitive: no match
    await speak(holder, "anything")  # the held item hears its carrier's square
    await speak(talker, "/me says hello")  # commands are not chat
    await speak(talker, "hello", privateOnly=True, targetId=far.id)  # private

    assert sorted(heard_by(talker)) == [
        "bell: Talker said hello there",
        "mat: hello there",
    ]
    assert heard_by(upstairs) == []
    assert heard_by(far) == ["beacon"]
    assert heard_by(holder) == ["pocket"]
    assert any(
        issue.startswith("Blank, rule 1: Heard has no text")
        for issue in _world_issues(server)
    )
    # Four players heard the first line, yet each rule fired once, and the bell's
    # own reply mentioning hello did not set it off again.


def test_text_comparisons_and_case():
    from app.item_rules.text_match import text_matches

    assert text_matches("Hello there", "hello", "starts_with", False)
    assert not text_matches("Hello there", "hello", "starts_with", True)
    assert text_matches("Hello there", "THERE", "ends_with", False)
    assert text_matches("Hello there", "lo th", "contains", True)
    assert not text_matches("Hello", "hello", "equals", True)


async def test_variable_condition_compares_text(world: World):
    owner = world.join("Owner", x=20, y=20)

    def when(comparison: str, value: str, case: bool | None = None) -> dict:
        args: dict[str, object] = {
            "subject": "{var:word}",
            "comparison": comparison,
            "value": value,
        }
        if case is not None:
            args["case_sensitive"] = case
        return {"kind": "variable", "args": args}

    item = place(
        world,
        owner,
        ruleVariables=[
            {"name": "word", "valueType": "text", "initial": "Open Sesame"},
            {"name": "key", "valueType": "text", "initial": "sesame"},
        ],
    )
    engine = world.server.item_runtime.rules
    passed = []
    for index, condition in enumerate(
        [
            when("equals", "open sesame"),  # saved Equals stays case-sensitive
            when("equals", "open sesame", False),
            when("contains", "{var:key}", False),
            when("starts_with", "Open"),
            when("ends_with", "SAME", True),
        ]
    ):
        stored = validate_rules(
            [
                rule(
                    [say("ok", "actor")],
                    conditions=[condition],
                    rule_id=f"c{index}",
                    author=owner.user_id,
                )
            ]
        )[0]
        world.transport.clear()
        item.params["rules"] = [stored]
        await engine.run_rule(item, stored, owner)
        passed.append(chat(world, owner) == ["ok"])
    assert passed == [False, True, True, True, False]


async def test_variable_condition_resolves_placeholders_before_comparing(
    world: World,
):
    owner = world.join("Owner", x=20, y=20)

    def when(name: str, comparison: str, value: str, **extra) -> dict:
        args = {"subject": f"{{var:{name}}}", "comparison": comparison, "value": value}
        return {"kind": "variable", "args": args, **extra}

    item = place(
        world,
        owner,
        ruleVariables=[
            {"name": "score", "valueType": "number", "initial": 7},
            {"name": "best", "valueType": "number", "initial": 12},
            {"name": "word", "valueType": "text", "initial": "Sesame"},
            {"name": "copy", "valueType": "text", "initial": "Sesame"},
            {
                "name": "door",
                "valueType": "list",
                "options": ["Open", "Shut"],
                "initial": "Open",
            },
            {"name": "said", "valueType": "text", "initial": "OPEN"},
        ],
    )
    engine = world.server.item_runtime.rules
    passed = []
    for index, condition in enumerate(
        [
            when("score", "less", "{var:best}"),
            when("score", "greater", "{var:best}"),
            when("score", "equals", "7"),
            when("word", "equals", "{var:copy}"),  # case-sensitive by default
            when("door", "equals", "{var:said}", case_sensitive=False),
            when("door", "equals", "{var:said}"),
            when("score", "less", "{var:word}"),  # not a number: no match
            when("word", "equals", "{var:copy}", negate=True),
        ]
    ):
        if "case_sensitive" in condition:
            condition["args"]["case_sensitive"] = condition.pop("case_sensitive")
        stored = validate_rules(
            [
                rule(
                    [say("ok", "actor")],
                    conditions=[condition],
                    rule_id=f"v{index}",
                    author=owner.user_id,
                )
            ]
        )[0]
        world.transport.clear()
        item.params["rules"] = [stored]
        await engine.run_rule(item, stored, owner)
        passed.append(chat(world, owner) == ["ok"])
    assert passed == [True, False, True, True, True, False, False, False]


def test_variable_condition_value_offers_variable_inserts():
    from app.item_rules.registry import RULE_KINDS

    value = next(f for f in RULE_KINDS["variable"].fields if f["id"] == "value")
    assert value.get("variables") is True
