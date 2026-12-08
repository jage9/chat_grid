"""Item rules: what players see when rules fire, and what the stored world keeps."""

from __future__ import annotations

import json

import pytest

from app.item_type_handlers import get_item_type_handler
from app.models import (
    BroadcastChatMessagePacket,
    ItemActionResultPacket,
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


def say(text: str, to: str = "nearby") -> dict:
    return {"kind": "say", "args": {"text": text, "to": to}}


async def use(world: World, actor, item) -> ItemActionResultPacket:
    world.server.item_runtime.item_last_use_ms.clear()
    await world.server._handle_message(
        actor, json.dumps({"type": "item_use", "itemId": item.id})
    )
    return world.transport.last_packet_of_type(actor, ItemActionResultPacket)


def place(world: World, actor, item_type="widget", **params):
    item = world.server.item_service.default_item(actor, item_type)
    for stored in params.get("rules", []):
        stored["authorId"] = stored["authorId"] or actor.user_id
    item.params.update(params)
    world.server.item_service.add_item(item)
    return item


async def test_used_rule_says_result_and_counts_without_changing_version(world: World):
    actor = world.join("Roller", x=20, y=20)
    nearby = world.join("Near", x=21, y=20)
    distant = world.join("Far", x=0, y=0)
    dice = place(
        world,
        actor,
        "dice",
        number=1,
        sides=1,
        useTextOthers="",
        ruleVariables=[{"name": "count", "valueType": "number", "initial": 0}],
        rules=[
            rule(
                [
                    {
                        "kind": "set_variable",
                        "args": {"name": "count", "operation": "add", "value": "1"},
                    },
                    say("{actor} got {result}, roll {var:count}"),
                ]
            )
        ],
    )
    version = dice.version
    world.transport.clear()

    await use(world, actor, dice)
    await use(world, actor, dice)

    assert chat(world, nearby) == ["Roller got 1, roll 1", "Roller got 1, roll 2"]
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

    saved = next(
        entry
        for entry in world.server.item_service.dump_state()
        if entry["id"] == item.id
    )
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
        rules=[rule([say("hi")])],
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
    result, copy = await duplicate(plain)
    assert copy.params["rules"] == []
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
            rule([say("hello", to="actor")], rule_id="c"),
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
            rule([say("second", to="actor")], rule_id="b"),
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
