"""Editing item rules through ordinary item interaction views."""

from __future__ import annotations

import json
from typing import Any

from app.models import ItemActionsResultPacket
from app.protocol_models.items import ItemInteractionResultPacket

from .conftest import World
from .test_item_rules import chat, place, rule, use
from app.sound_library import SoundResource
from app.sound_sources import PlaylistEntry


class Editor:
    """Drive the rules editor the way the web app presents it."""

    def __init__(self, world: World, client, item) -> None:
        self.world, self.client, self.item = world, client, item
        self.session: str | None = None
        self.sequence = 0
        self.view: Any = None

    async def send(self, action, value: str | None = None) -> Any:
        self.sequence += 1
        packet = {
            "type": "item_interaction",
            "itemId": self.item.id,
            "requestId": f"r{self.sequence}",
            "action": action if isinstance(action, dict) else action.model_dump(),
            **({"value": value} if value is not None else {}),
            **({"sessionId": self.session} if self.session else {}),
        }
        await self.world.server._handle_message(self.client, json.dumps(packet))
        result = self.world.transport.last_packet_of_type(
            self.client, ItemInteractionResultPacket
        )
        if result.ok:
            self.session = result.sessionId
            self.view = result.view or self.view
        return result

    async def open(self) -> ItemInteractionResultPacket:
        return await self.send({"id": "rules.list", "data": {"fresh": "1"}})

    async def variables(self) -> ItemInteractionResultPacket:
        """Open Variables the way its item action does."""
        return await self.send({"id": "rules.variables", "data": {"fresh": "1"}})

    def row(self, label_start: str):
        return next(r for r in self.view.rows if r.label.startswith(label_start))

    async def choose(self, label_start: str, value: str | None = None):
        return await self.send(self.row(label_start).action, value)

    async def menu(self, label_start: str, entry: str):
        """Pick an entry from a row's actions menu, as the context menu keys do."""
        offered = self.row(label_start).menu
        return await self.send(next(e for e in offered if e.id == entry).action)

    async def adjust(self, label_start: str, operation: str):
        return await self.send(self.row(label_start).adjust, operation)

    async def type_into(self, label_start: str, text: str):
        entry = await self.choose(label_start)
        assert entry.view.kind == "text"
        return await self.send(entry.view.submit, text)


async def build_greeting(editor: Editor, text: str) -> ItemInteractionResultPacket:
    await editor.choose("Add rule")
    await editor.choose("Add action")
    await editor.type_into("Text", text)
    await editor.send(editor.view.back)
    return await editor.choose("Save rule")


async def test_author_builds_a_rule_from_server_views_and_it_runs(world: World):
    owner = world.join("Owner", x=20, y=20)
    item = place(world, owner)
    item.title = "Bell"
    editor = Editor(world, owner, item)

    opened = await editor.open()
    assert opened.ok and opened.message == "Rules. Add rule"
    added = await editor.choose("Add rule")
    assert added.message == "Edit rule. Enabled, on"
    assert [r.label for r in editor.view.rows] == [
        "Enabled, on",
        "Trigger: When used",
        "Add condition",
        "Add action",
        "Cooldown, 0",
        "Save rule",
    ]
    cooldown = editor.row("Cooldown")
    assert "Milliseconds" in cooldown.tooltip and cooldown.adjust is not None
    # The shared help reads the range from the row's field.
    assert cooldown.field is not None and cooldown.field.range is not None
    assert (cooldown.field.range.min, cooldown.field.range.max) == (0, 3_600_000)
    assert cooldown.field.range.step == 500
    assert (await editor.adjust("Cooldown", "next")).message == "500"

    action = await editor.choose("Add action")
    assert action.message == "Action. Kind, Say"
    # Each kind carries its own help, read for the chosen one.
    kind_field = editor.row("Kind").field
    assert kind_field is not None and kind_field.value == "say"
    assert kind_field.options[0].label == "Say" and kind_field.options[0].tooltip
    assert (await editor.type_into("Text", "Welcome, {actor}.")).message == (
        "Welcome, {actor}."
    )
    labels = [row.label for row in editor.view.rows]
    assert "Who, everyone" in labels and "Where, nearby" in labels
    assert (await editor.adjust("Who", "previous")).message == "others"
    assert (await editor.adjust("Who", "previous")).message == "actor"
    # Where changes nothing for the actor alone, so it is not offered.
    assert not any(row.label.startswith("Where") for row in editor.view.rows)
    kinds = await editor.choose("Kind")
    assert [r.label for r in kinds.view.rows] == [
        "Say",
        "Play sound",
        "Set variable",
        "Switch setting",
        "Wait",
        "Pick",
        "Random number",
        "Create item",
        "Consume item",
        "Exchange",
        "Teleport",
        "Choose",
        "Ask",
        "End rule",
        "Go to",
        "Move item",
    ]
    await editor.send(kinds.view.back)
    await editor.send(editor.view.back)
    saved = await editor.choose("Save rule")
    assert saved.message == "Saved. When used, say to actor: Welcome, {actor}."
    assert item.params["rules"][0]["authorId"] == owner.user_id
    assert item.params["rules"][0]["cooldownMs"] == 500

    await use(world, owner, item)
    assert "Welcome, Owner." in chat(world, owner)


async def test_play_sound_field_accepts_declared_variable_templates(world: World):
    owner = world.join("Owner", x=20, y=20)
    item = place(
        world,
        owner,
        ruleVariables=[{"name": "selectedSound", "valueType": "text", "initial": ""}],
        rules=[rule([{"kind": "play_sound", "args": {"sound": "sound:builtin-spin"}}])],
    )
    editor = Editor(world, owner, item)
    await editor.open()
    await editor.choose("1.")
    await editor.choose("Edit")
    await editor.choose("Then: play Spin")

    sound_row = editor.row("Sound")
    assert sound_row.sound is not None and sound_row.sound.value == "sound:builtin-spin"
    assert [entry.id for entry in sound_row.menu] == ["template"]
    sound = await editor.menu("Sound", "template")
    assert [entry.value for entry in sound.view.inserts] == [
        "{actor}",
        "{item}",
        "{result}",
        "{description}",
        "{message}",
        "{recipient}",
        "{var:selectedSound}",
    ]
    accepted = await editor.send(sound.view.submit, "{var:selectedSound}")
    assert accepted.ok

    sound = await editor.menu("Sound", "template")
    rejected = await editor.send(sound.view.submit, "{var:missing}")
    assert not rejected.ok and "declared {var:name}" in rejected.message
    await editor.send(editor.view.back)
    await editor.send(editor.view.back)
    saved = await editor.choose("Save rule")
    assert saved.ok
    assert (
        item.params["rules"][0]["actions"][0]["args"]["sound"] == "{var:selectedSound}"
    )


async def test_play_sound_editor_normalizes_display_name_to_stable_reference(
    world: World,
):
    owner = world.join("Owner", x=20, y=20)
    item = place(
        world,
        owner,
        rules=[rule([{"kind": "play_sound", "args": {"sound": "sound:builtin-spin"}}])],
    )
    editor = Editor(world, owner, item)
    await editor.open()
    await editor.choose("1.")
    await editor.choose("Edit")
    await editor.choose("Then: play Spin")
    await editor.menu("Sound", "template")
    changed = await editor.send(editor.view.submit, "sPiN")
    assert changed.ok and changed.message == "Spin"
    await editor.send(editor.view.back)
    saved = await editor.choose("Save rule")

    assert saved.ok
    assert (
        item.params["rules"][0]["actions"][0]["args"]["sound"] == "sound:builtin-spin"
    )


async def test_play_sound_selection_mode_is_offered_only_for_playlists(world: World):
    owner = world.join("Owner", x=20, y=20)
    item = place(world, owner)
    resource = SoundResource(
        id="chimes",
        name="Chimes",
        source="link",
        kind="playlist",
        entries=[
            PlaylistEntry(
                title="First",
                url="https://audio.example/first.ogg",
                kind="recording",
                duration=2,
            ),
            PlaylistEntry(
                title="Live", url="https://audio.example/live", kind="stream"
            ),
        ],
    )
    world.server.sound_library.resources["chimes"] = resource
    editor = Editor(world, owner, item)
    await editor.open()
    await editor.choose("Add rule")
    await editor.choose("Add action")
    await editor.choose("Kind")
    await editor.choose("Play sound")
    assert not any(row.label.startswith("Selection") for row in editor.view.rows)

    prompt = await editor.choose("Sound")
    resource.entries = [
        PlaylistEntry(
            title="Unknown duration",
            url="https://audio.example/live.mp3",
            kind="recording",
        )
    ]
    stale = await editor.send(prompt.view.submit, "sound:chimes")
    assert not stale.ok and "no available recordings" in stale.message
    resource.entries = [
        PlaylistEntry(
            title="First",
            url="https://audio.example/first.ogg",
            kind="recording",
            duration=2,
        ),
        PlaylistEntry(title="Live", url="https://audio.example/live", kind="stream"),
    ]
    await editor.send(prompt.view.submit, "sound:chimes")
    mode = next(row for row in editor.view.rows if row.label.startswith("Selection"))
    assert mode.label == "Selection, Random"
    await editor.choose("Selection")
    assert [row.label for row in editor.view.rows] == [
        "Random",
        "Sequential",
        "Shuffle",
    ]
    assert all(row.tooltip for row in editor.view.rows)
    await editor.choose("Sequential")
    assert (
        next(row for row in editor.view.rows if row.label.startswith("Selection")).label
        == "Selection, Sequential"
    )
    await editor.choose("Selection")
    await editor.choose("Shuffle")
    assert (
        next(row for row in editor.view.rows if row.label.startswith("Selection")).label
        == "Selection, Shuffle"
    )
    await editor.send(editor.view.back)
    saved = await editor.choose("Save rule")
    assert (
        saved.ok and item.params["rules"][0]["actions"][0]["args"]["mode"] == "shuffle"
    )


async def test_stale_save_is_refused_then_retried_and_bad_values_are_rejected(
    world: World,
):
    owner = world.join("Owner", x=20, y=20)
    helper = world.join("Helper", x=20, y=20)
    item = place(world, owner)
    mine, theirs = Editor(world, owner, item), Editor(world, helper, item)
    await mine.open()
    await theirs.open()
    await theirs.choose("Add rule")
    await theirs.choose("Add action")
    await theirs.type_into("Text", "Second")
    await theirs.send(theirs.view.back)

    await mine.choose("Add rule")
    await mine.choose("Add action")
    await mine.type_into("Text", "First")
    await mine.send(mine.view.back)
    assert (await mine.choose("Save rule")).ok

    stale = await theirs.choose("Save rule")
    assert not stale.ok and stale.message == "Item changed. Review and retry."
    assert len(item.params["rules"]) == 1
    assert (await theirs.choose("Save rule")).ok
    assert len(item.params["rules"]) == 2

    await theirs.choose("1.")
    await theirs.choose("Edit")
    refused = await theirs.type_into("Cooldown", "99999999")
    assert not refused.ok and "limits" in refused.message


async def test_only_rule_authors_see_or_open_rules_and_remote_editing_works(
    world: World,
):
    owner = world.join("Owner", x=20, y=20)
    item = place(world, owner)
    plain = world.join("Plain", x=20, y=20, permissions={"item.edit.any", "item.use"})
    refused = await Editor(world, plain, item).open()
    assert not refused.ok and "permission" in refused.message
    await world.server._handle_message(
        plain,
        json.dumps({"type": "item_actions", "requestId": "a", "itemIds": [item.id]}),
    )
    offers = world.transport.last_packet_of_type(plain, ItemActionsResultPacket)
    assert not {"rules", "variables"} & {action.id for action in offers.items[item.id]}
    refused = await Editor(world, plain, item).variables()
    assert not refused.ok and "permission" in refused.message

    far = world.join("Far", x=0, y=0)
    assert (await Editor(world, far, item).open()).ok


async def test_leaving_a_changed_draft_asks_first_and_test_and_watch_trace(
    world: World,
):
    owner = world.join("Owner", x=20, y=20)
    item = place(world, owner)
    item.title = "Bell"
    editor = Editor(world, owner, item)
    await editor.open()
    await editor.choose("Add rule")
    ask = await editor.send(editor.view.back)
    assert (
        ask.view.kind == "confirm"
        and ask.view.message == "Discard your unsaved changes?"
    )
    back = await editor.send(ask.view.back)
    assert back.view.title == "Edit rule"
    await editor.choose("Add condition")
    await editor.adjust("Kind", "next")
    assert editor.row("Kind").label == "Kind, Holding"
    await editor.adjust("Not", "next")
    await editor.send(editor.view.back)
    await editor.choose("Add action")
    await editor.type_into("Text", "Hands free")
    await editor.send(editor.view.back)
    await editor.choose("Save rule")

    await editor.choose("1.")
    world.transport.clear()
    checked = await editor.choose("Check")
    assert checked.message == (
        "not holding tag : passed. say to everyone nearby: Hands free: would run."
    )
    assert "Hands free" not in chat(world, owner)
    ran = await editor.choose("Run now")
    assert ran.message == "Running."
    await world.server.item_runtime.rules.settle()
    assert "Hands free" in chat(world, owner)
    assert "Rules, Bell, rule 1: say to everyone nearby: Hands free: done." in chat(
        world, owner
    )
    await editor.send(editor.view.back)
    assert (await editor.choose("Watch")).message == "on"
    world.transport.clear()
    await use(world, owner, item)
    assert "Rules, Bell, rule 1: say to everyone nearby: Hands free: done." in chat(
        world, owner
    )


async def test_move_delete_variables_and_reset(world: World):
    owner = world.join("Owner", x=20, y=20)
    item = place(world, owner)
    editor = Editor(world, owner, item)
    await editor.open()
    for text in ("A", "B"):
        await build_greeting(editor, text)
    # A rule's actions menu moves it; the cursor follows the rule.
    assert [e.id for e in editor.row("1.").menu] == [
        "edit",
        "check",
        "run",
        "down",
        "delete",
    ]
    moved = await editor.menu("2.", "up")
    assert moved.message == "Moved to 1."
    assert moved.view.focus == f"rule:{item.params['rules'][0]['id']}"
    assert [r["actions"][0]["args"]["text"] for r in item.params["rules"]] == ["B", "A"]
    assert "up" not in {e.id for e in editor.row("1.").menu}
    # A malformed direction is refused and moves nothing.
    down = next(e for e in editor.row("1.").menu if e.id == "down").action
    sideways = down.model_dump()
    sideways["data"] = {**sideways["data"], "direction": "sideways"}
    refused = await editor.send(sideways)
    assert not refused.ok and "up or down" in refused.message
    assert [r["actions"][0]["args"]["text"] for r in item.params["rules"]] == ["B", "A"]
    await editor.choose("1.")
    assert not any(r.label.startswith("Move") for r in editor.view.rows)
    confirm = await editor.choose("Delete")
    assert confirm.view.kind == "confirm"
    deleted = await editor.send(confirm.view.submit)
    assert deleted.message == "Rule deleted."
    assert [r["actions"][0]["args"]["text"] for r in item.params["rules"]] == ["A"]

    await editor.variables()
    await editor.choose("Add variable")
    await editor.adjust("Type", "next")
    await editor.adjust("Type", "next")
    await editor.adjust("Type", "next")
    assert editor.row("Type").label == "Type, List of choices"
    await editor.type_into("Choices", 'calm, "wary, alert"')
    await editor.type_into("Starting value", "wary, alert")
    await editor.send(editor.view.back)
    saved = await editor.choose("Save variables")
    assert saved.ok, saved.message
    assert item.params["ruleVariables"] == [
        {
            "name": "var1",
            "valueType": "list",
            "options": ["calm", "wary, alert"],
            "initial": "wary, alert",
        }
    ]
    item.ruleState = {"vars": {"var1": "calm"}}
    owner.rule_visits.add((item.id, "x"))
    await editor.variables()
    assert editor.row("var1").label.endswith("now calm")
    reset = await editor.choose("Reset")
    assert reset.message == "Values and memory reset."
    assert item.ruleState == {} and not owner.rule_visits


async def test_a_sound_field_offers_the_chooser_and_checks_the_library(world: World):
    owner = world.join("Owner", x=20, y=20)
    item = place(world, owner)
    editor = Editor(world, owner, item)
    await editor.open()
    await editor.choose("Add rule")
    await editor.choose("Add action")
    await editor.adjust("Kind", "next")
    sound = editor.row("Sound")
    assert sound.label == "Sound, none"
    assert sound.sound.purpose == "one-shot" and sound.sound.value == ""

    missing = await editor.send(sound.action, "sound:no-such-sound")
    assert not missing.ok
    picked = await editor.send(sound.action, "sound:builtin-roll")
    assert picked.message == "Dice roll"
    assert editor.row("Sound").label == "Sound, Dice roll"
    assert editor.view.title == "Action"


async def test_rule_text_offers_its_variables_for_insertion(world: World):
    owner = world.join("Owner", x=20, y=20)
    item = place(world, owner, ruleVariables=[{"name": "mood", "valueType": "text"}])
    editor = Editor(world, owner, item)
    await editor.open()
    await editor.choose("Add rule")
    await editor.choose("Add action")
    entry = await editor.choose("Text")
    assert [insert.value for insert in entry.view.inserts] == [
        "{actor}",
        "{item}",
        "{result}",
        "{description}",
        "{message}",
        "{recipient}",
        "{var:mood}",
    ]
    assert entry.view.inserts[6].label == "mood"
    await editor.send(entry.view.back)
    await editor.adjust("Who", "next")
    await editor.send(editor.view.back)
    cooldown = await editor.choose("Cooldown")
    assert cooldown.view.inserts == []


async def test_switch_setting_offers_the_items_own_settings(world: World):
    owner = world.join("Owner", x=20, y=20)
    item = place(world, owner)
    editor = Editor(world, owner, item)
    await editor.open()
    await editor.choose("Add rule")
    await editor.choose("Add action")
    while not editor.row("Kind").label.endswith("Switch setting"):
        await editor.adjust("Kind", "next")
    choices = await editor.choose("Setting")
    assert [r.label for r in choices.view.rows] == [
        "Enabled",
        "directional",
        "Play locally",
        "Microphone",
    ]
    chosen = await editor.choose("Enabled")
    assert chosen.message == "Enabled"
    assert editor.row("Kind").label == "Kind, Switch setting"
    assert editor.row("Turn").label == "Turn, flip"


async def test_holding_a_specific_item_offers_the_item_list(world: World):
    owner = world.join("Owner", x=20, y=20)
    gate = place(world, owner)
    far, near, badge = (place(world, owner) for _ in range(3))
    for item, title, x in ((far, "Far key", 30), (near, "Near key", 22)):
        item.title, item.x = title, x
    badge.title, badge.carrierId = "Badge", owner.id
    editor = Editor(world, owner, gate)
    await editor.open()
    await editor.choose("Add rule")
    await editor.choose("Add condition")
    while not editor.row("Kind").label.endswith("Holding"):
        await editor.adjust("Kind", "next")
    assert editor.row("Tag").label == "Tag"
    await editor.adjust("Match", "next")
    choices = await editor.choose("Item")
    labels = [r.label for r in choices.view.rows]
    # What you hold comes first, then the item list, nearest first.
    assert labels[0] == "Badge, held by you"
    assert labels.index(
        "Near key, 2 squares directly east, 22, 20, 0, Ground floor"
    ) < labels.index("Far key, 10 squares directly east, 30, 20, 0, Ground floor")
    chosen = await editor.choose("Near key")
    assert (
        chosen.message == "Near key, 2 squares directly east, 22, 20, 0, Ground floor"
    )
    assert editor.row("Item").label == "Item, Near key"
    assert gate.params["rules"] == []


async def test_parts_and_variables_move_from_their_actions_menu(world: World):
    owner = world.join("Owner", x=20, y=20)
    item = place(world, owner)
    editor = Editor(world, owner, item)
    await editor.open()
    await editor.choose("Add rule")
    for text in ("A", "B"):
        await editor.choose("Add action")
        await editor.type_into("Text", text)
        await editor.send(editor.view.back)
    moved = await editor.menu("Then: say to everyone nearby: B", "up")
    assert moved.message == "Moved to 1."
    assert moved.view.focus == "actions:0"
    then = [r.label for r in moved.view.rows if r.label.startswith("Then")]
    assert [label[-1] for label in then] == ["B", "A"]
    await editor.choose("Then: say to everyone nearby: B")
    assert not any(r.label.startswith("Move") for r in editor.view.rows)
    await editor.send(editor.view.back)
    removed = await editor.menu("Then: say to everyone nearby: A", "remove")
    assert removed.message == "Removed."
    await editor.choose("Save rule")
    assert [a["args"]["text"] for a in item.params["rules"][0]["actions"]] == ["B"]

    await editor.variables()
    for _ in range(2):
        await editor.choose("Add variable")
        await editor.send(editor.view.back)
    names = [r.label.split(",")[0] for r in editor.view.rows if r.id.startswith("var:")]
    moved = await editor.menu(names[1], "up")
    assert moved.view.focus == "var:0"
    await editor.choose("Save variables")
    assert [v["name"] for v in item.params["ruleVariables"]] == names[::-1]


async def test_random_number_fields_step_as_numbers_and_take_variables(
    world: World, monkeypatch
):
    from app.item_rules.kinds import actions
    from app.item_rules.model import validate_rules

    owner = world.join("Owner", x=20, y=20)
    item = place(
        world, owner, ruleVariables=[{"name": "n", "valueType": "number", "initial": 3}]
    )
    editor = Editor(world, owner, item)
    await editor.open()
    await editor.choose("Add rule")
    await editor.choose("Add action")
    kinds = await editor.choose("Kind")
    await editor.send(
        next(r for r in kinds.view.rows if r.label == "Random number").action
    )

    count = editor.row("Count")
    assert count.adjust is not None and count.field.valueType == "number"
    assert (count.field.range.min, count.field.range.max) == (1, 100)
    assert (await editor.adjust("Count", "next")).message == "2"
    for label in ("Minimum", "Maximum"):
        field = editor.row(label).field
        assert (field.range.min, field.range.max) == (-1_000_000, 1_000_000)
    assert (await editor.type_into("Minimum", "0")).message == "0"
    assert (await editor.adjust("Minimum", "previous")).message == "-1"
    assert (await editor.type_into("Minimum", "1")).message == "1"
    assert (await editor.type_into("Maximum", "6")).message == "6"
    refused = await editor.type_into("Minimum", "lots")
    assert not refused.ok and refused.message == "Minimum needs a number or a variable."
    await editor.send(editor.view.back)

    # Enter offers the item's variables, and a variable can't be stepped.
    entry = await editor.choose("Count")
    assert "{var:n}" in [insert.value for insert in entry.view.inserts]
    assert (await editor.send(entry.view.submit, "{var:n}")).ok
    stepped = await editor.adjust("Count", "next")
    assert not stepped.ok
    assert stepped.message == "Count uses a variable. Press Enter to edit it."
    await editor.send(editor.view.back)
    await editor.choose("Save rule")
    saved = item.params["rules"][0]["actions"][0]["args"]
    assert saved == {"count": "{var:n}", "minimum": 1, "sides": 6}

    monkeypatch.setattr(actions.random, "randint", lambda low, high: high)
    world.transport.clear()
    item.params["rules"][0]["actions"].append(
        {"kind": "say", "args": {"text": "{result}", "who": "actor"}}
    )
    item.params["rules"] = validate_rules(item.params["rules"])
    await use(world, owner, item)
    assert chat(world, owner)[-1] == "6, 6, 6 (total 18)"

    # Rules saved when these were text keep working, written numbers become numbers.
    older = validate_rules(
        [
            {
                "id": "old",
                "when": {"kind": "used"},
                "actions": [
                    {
                        "kind": "roll",
                        "args": {"count": "2", "minimum": "1", "sides": "5000000"},
                    }
                ],
            }
        ]
    )
    assert older[0]["actions"][0]["args"] == {
        "count": 2,
        "minimum": 1,
        "sides": 1_000_000,
    }


async def test_pick_memory_restarts_only_when_its_rule_actions_change(world: World):
    from app.item_rules.model import set_shown_variable

    from .test_item_rules import rule, say

    owner = world.join("Owner", x=20, y=20)

    def pick(choices: str) -> dict:
        return {
            "kind": "pick_random",
            "args": {"choices": choices, "mode": "sequential"},
        }

    letters = "a, b, c, d, e"
    item = place(
        world,
        owner,
        useTextOthers="",
        ruleVariables=[
            {"name": "list", "valueType": "text", "initial": "x, y", "shown": True}
        ],
        rules=[
            rule(
                [
                    pick(letters),
                    say("first {result}"),
                    pick("{var:list}"),
                    say("second {result}"),
                ]
            ),
            rule([pick(letters), say("other {result}")], rule_id="r2"),
        ],
    )

    async def heard() -> list[str]:
        world.transport.clear()
        await use(world, owner, item)
        return chat(world, owner)

    assert await heard() == ["first a", "second x", "other a"]
    # The second pick now offers the same choices, so it starts over behind the first.
    set_shown_variable(item, "list", letters)
    assert await heard() == ["first b", "second a", "other b"]

    editor = Editor(world, owner, item)
    await editor.open()
    # An unrelated variable edit keeps every rule's place.
    await editor.variables()
    await editor.choose("list")
    await editor.type_into("Starting value", "z")
    await editor.send(editor.view.back)
    await editor.choose("Save variables")
    assert await heard() == ["first c", "second b", "other c"]

    # Swapping the two picks, each with its say, starts both over.
    await editor.open()
    await editor.choose("1.")
    await editor.choose("Edit")
    for index in (2, 1, 3, 2):
        row = next(r for r in editor.view.rows if r.id == f"actions:{index}")
        assert (await editor.send(next(e for e in row.menu if e.id == "up").action)).ok
    await editor.choose("Save rule")
    assert await heard() == ["second a", "first a", "other d"]

    # Saving the other rule unchanged keeps its place.
    await editor.choose("2.")
    await editor.choose("Edit")
    await editor.choose("Save rule")
    assert (await heard())[-1] == "other e"


async def test_random_number_refuses_malformed_placeholders(world: World):
    from app.item_rules.model import validate_rules

    owner = world.join("Owner", x=20, y=20)
    item = place(world, owner)
    editor = Editor(world, owner, item)
    await editor.open()
    await editor.choose("Add rule")
    await editor.choose("Add action")
    kinds = await editor.choose("Kind")
    await editor.send(
        next(r for r in kinds.view.rows if r.label == "Random number").action
    )
    for typed in ("{var:n", "{var:n} + 1", "{var:2x}", "{}"):
        refused = await editor.type_into("Count", typed)
        assert not refused.ok, typed
        assert refused.message == "Count needs a number or a variable."
        await editor.send(editor.view.back)
    assert (await editor.type_into("Count", " {var:n} ")).ok
    assert (await editor.type_into("Count", "3")).message == "3"
    # Saved rules keep variable references and written numbers.
    stored = validate_rules(
        [
            {
                "id": "r",
                "when": {"kind": "used"},
                "actions": [
                    {
                        "kind": "roll",
                        "args": {"count": "{var:dice}", "minimum": "1", "sides": "6"},
                    }
                ],
            }
        ]
    )
    assert stored[0]["actions"][0]["args"]["count"] == "{var:dice}"


async def test_labels_and_go_to_are_authored_in_the_rule_editor(world: World):
    owner = world.join("Owner", x=20, y=20)
    item = place(world, owner)
    editor = Editor(world, owner, item)
    await editor.open()
    await editor.choose("Add rule")
    await editor.choose("Add action")
    await editor.type_into("Text", "again")
    labelled = await editor.type_into("Label", "top")
    assert labelled.ok and editor.row("Label").label == "Label, top"
    await editor.send(editor.view.back)
    await editor.choose("Add action")
    await editor.send(editor.row("Kind").action, "go_to")
    # Go to offers the rule's labels as choices.
    options = await editor.choose("Go to")
    assert [r.label for r in options.view.rows] == ["top"]
    await editor.send(options.view.rows[0].action)
    await editor.send(editor.view.back)
    # Renaming the label carries the Go to with it.
    await editor.choose("Then: top:")
    await editor.type_into("Label", "round")
    await editor.send(editor.view.back)
    assert editor.row("Then: go to").label == "Then: go to round"
    # A second action cannot reuse the label.
    await editor.choose("Then: go to")
    refused = await editor.type_into("Label", "Round")
    assert (
        not refused.ok
        and refused.message == "Another action is already labelled Round."
    )
    await editor.send(editor.view.back)
    await editor.send(editor.view.back)
    saved = await editor.choose("Save rule")
    assert saved.ok, saved.message
    actions = item.params["rules"][0]["actions"]
    assert actions[0]["label"] == "round" and actions[1]["args"]["target"] == "round"


async def test_variables_is_its_own_item_action_and_closes_when_done(world: World):
    owner = world.join("Owner", x=20, y=20)
    item = place(world, owner)
    await world.server._handle_message(
        owner,
        json.dumps({"type": "item_actions", "requestId": "a", "itemIds": [item.id]}),
    )
    offers = world.transport.last_packet_of_type(owner, ItemActionsResultPacket)
    ids = [action.id for action in offers.items[item.id]]
    assert ids[ids.index("rules") + 1] == "variables"

    editor = Editor(world, owner, item)
    await editor.open()
    # The rules list no longer carries Variables.
    assert not any(r.label.startswith("Variables") for r in editor.view.rows)
    opened = await editor.variables()
    assert opened.message == "Variables. Add variable"
    # Escape with nothing changed closes.
    left = await editor.send(editor.view.back)
    assert left.ok and left.close

    await editor.variables()
    await editor.choose("Add variable")
    await editor.send(editor.view.back)
    asked = await editor.send(editor.view.back)
    assert asked.view.kind == "confirm"
    discarded = await editor.send(asked.view.submit)
    assert discarded.close and discarded.message == "Changes discarded."
    assert item.params["ruleVariables"] == []

    await editor.variables()
    await editor.choose("Add variable")
    await editor.send(editor.view.back)
    # Another author saves first: the stale save is refused, then retried.
    item.version += 1
    stale = await editor.choose("Save variables")
    assert not stale.ok and stale.message == "Item changed. Review and retry."
    saved = await editor.choose("Save variables")
    assert saved.close and saved.message == "Variables saved."
    assert [v["name"] for v in item.params["ruleVariables"]] == ["var1"]


async def test_actions_insert_before_and_duplicate_after_from_their_menu(world: World):
    from .test_item_rules import rule, say
    from .test_rule_go_to import go_to, labelled

    owner = world.join("Owner", x=20, y=20)
    guarded = {**say("A"), "conditions": [{"kind": "chance", "args": {"percent": 50}}]}
    item = place(
        world,
        owner,
        rules=[rule([guarded, labelled("two", say("B")), go_to("two")])],
    )
    editor = Editor(world, owner, item)
    await editor.open()
    await editor.choose("1.")
    await editor.choose("Edit")

    async def pick(index: int, entry: str):
        row = next(r for r in editor.view.rows if r.id == f"actions:{index}")
        return await editor.send(next(e for e in row.menu if e.id == entry).action)

    # Duplicate goes right after, selected, with its own conditions.
    copied = await pick(0, "duplicate")
    assert copied.message == "Duplicated." and copied.view.focus == "actions:1"
    # A labelled action's copy leaves the label behind; a Go to keeps its target.
    await pick(2, "duplicate")
    await pick(4, "duplicate")
    # Add action here opens a new action before the selected one.
    inserted = await pick(2, "insert")
    assert inserted.view.id == "rules.part.r1.actions.2"
    await editor.type_into("Text", "new")
    await editor.send(editor.view.back)
    await pick(0, "insert")
    await editor.type_into("Text", "first")
    await editor.send(editor.view.back)
    await editor.choose("Save rule")

    actions = item.params["rules"][0]["actions"]
    assert [
        (a.get("label"), a["kind"], a["args"].get("text") or a["args"].get("target"))
        for a in actions
    ] == [
        (None, "say", "first"),
        (None, "say", "A"),
        (None, "say", "A"),
        (None, "say", "new"),
        ("two", "say", "B"),
        (None, "say", "B"),
        (None, "go_to", "two"),
        (None, "go_to", "two"),
    ]
    assert actions[1]["conditions"] == actions[2]["conditions"]
    assert actions[1]["conditions"] is not actions[2]["conditions"]

    # A full list refuses both.
    full = place(world, owner, rules=[rule([say("x")] * 500)])
    editor = Editor(world, owner, full)
    await editor.open()
    await editor.choose("1.")
    await editor.choose("Edit")
    for entry in ("duplicate", "insert"):
        refused = await pick(0, entry)
        assert not refused.ok and refused.message == "A rule holds up to 500 actions."
