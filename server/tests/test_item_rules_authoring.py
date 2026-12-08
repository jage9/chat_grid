"""Editing item rules: what an author sees and what the stored item keeps."""

from __future__ import annotations

import json

from app.models import ItemActionsResultPacket, ItemRulesAuthoringResultPacket

from .conftest import World
from .test_item_rules import chat, place, say, use


async def author(world: World, client, action: str, item, **fields):
    await world.server._handle_message(
        client,
        json.dumps(
            {
                "type": "item_rules_authoring",
                "action": action,
                "requestId": action,
                "itemId": item.id,
                **fields,
            }
        ),
    )
    return world.transport.last_packet_of_type(client, ItemRulesAuthoringResultPacket)


NEW_RULE = {
    "id": "greet",
    "when": {"kind": "used"},
    "conditions": [{"kind": "once_per_actor", "args": {"period": "visit"}}],
    "actions": [say("Welcome, {actor}.")],
}


async def test_author_saves_a_rule_that_then_runs_and_reads_as_a_sentence(world: World):
    owner = world.join("Owner", x=20, y=20)
    item = place(world, owner)
    opened = await author(world, owner, "inspect", item)
    assert opened.ok and opened.rules == []
    assert {"used", "chance", "say"} <= {kind.kind for kind in opened.kinds}

    saved = await author(
        world, owner, "save", item, rule=NEW_RULE, expectedRevision=opened.revision
    )
    assert saved.ok and saved.revision != opened.revision
    assert (
        saved.rules[0].summary
        == "When used, if once per visit, say to nearby: Welcome, {actor}."
    )
    assert item.params["rules"][0]["authorId"] == owner.user_id

    await use(world, owner, item)
    assert "Welcome, Owner." in chat(world, owner)


async def test_stale_editor_and_missing_permission_leave_rules_unchanged(world: World):
    owner = world.join("Owner", x=20, y=20)
    item = place(world, owner)
    opened = await author(world, owner, "inspect", item)
    await author(
        world, owner, "save", item, rule=NEW_RULE, expectedRevision=opened.revision
    )

    stale = await author(
        world,
        owner,
        "save",
        item,
        rule={**NEW_RULE, "id": "other"},
        expectedRevision=opened.revision,
    )
    assert not stale.ok and "changed" in stale.message
    assert [rule["id"] for rule in item.params["rules"]] == ["greet"]

    editor = world.join("Editor", x=20, y=20, permissions={"item.edit.any", "item.use"})
    refused = await author(world, editor, "inspect", item)
    assert not refused.ok and refused.rules is None
    await world.server._handle_message(
        editor,
        json.dumps({"type": "item_actions", "requestId": "a", "itemIds": [item.id]}),
    )
    offers = world.transport.last_packet_of_type(editor, ItemActionsResultPacket)
    assert "rules" not in [action.id for action in offers.items[item.id]]
    await world.server._handle_message(
        owner,
        json.dumps({"type": "item_actions", "requestId": "b", "itemIds": [item.id]}),
    )
    offers = world.transport.last_packet_of_type(owner, ItemActionsResultPacket)
    assert "rules" in [action.id for action in offers.items[item.id]]


async def test_test_traces_privately_without_using_turns_and_watch_follows_uses(
    world: World,
):
    owner = world.join("Owner", x=20, y=20)
    item = place(world, owner)
    opened = await author(world, owner, "inspect", item)
    saved = await author(
        world, owner, "save", item, rule=NEW_RULE, expectedRevision=opened.revision
    )

    tested = await author(world, owner, "test", item, ruleId="greet")
    assert tested.ok and tested.trace == [
        "once per visit: passed.",
        "say to nearby: Welcome, {actor}.: done.",
    ]
    world.transport.clear()
    await use(world, owner, item)
    assert "Welcome, Owner." in chat(world, owner)

    watching = await author(world, owner, "watch", item, watch=True)
    assert watching.watching
    world.transport.clear()
    await use(world, owner, item)
    assert chat(world, owner) == [
        "Rules, widget, rule 1: Stopped at once per visit: failed."
    ]
    assert saved.ok


async def test_move_delete_variables_and_reset(world: World):
    owner = world.join("Owner", x=20, y=20)
    item = place(world, owner)
    revision = (await author(world, owner, "inspect", item)).revision
    for rule_id in ("a", "b"):
        result = await author(
            world,
            owner,
            "save",
            item,
            rule={**NEW_RULE, "id": rule_id},
            expectedRevision=revision,
        )
        revision = result.revision
    moved = await author(
        world,
        owner,
        "move",
        item,
        ruleId="b",
        direction="up",
        expectedRevision=revision,
    )
    assert [rule.id for rule in moved.rules] == ["b", "a"]
    deleted = await author(
        world, owner, "delete", item, ruleId="a", expectedRevision=moved.revision
    )
    assert [rule.id for rule in deleted.rules] == ["b"]

    declared = await author(
        world,
        owner,
        "variables",
        item,
        variables=[{"name": "count", "valueType": "number", "initial": 3}],
        expectedRevision=deleted.revision,
    )
    assert declared.ok and declared.variables[0].value == 3
    item.ruleState = {"vars": {"count": 9}, "seen": {"b": {"x": 1}}}
    owner.rule_visits.add((item.id, "b"))
    assert (await author(world, owner, "inspect", item)).variables[0].value == 9
    reset = await author(world, owner, "reset", item)
    assert reset.ok and reset.variables[0].value == 3 and item.ruleState == {}
    assert reset.revision == declared.revision
    assert (item.id, "b") not in owner.rule_visits
