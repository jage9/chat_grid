"""Play sound rules that pick one recording from a playlist or a named library sound."""

from __future__ import annotations

from typing import Literal

from app.protocol_models.audio import ItemUseSoundPacket
from app.sound_library import LINK_PERMISSION, SoundResource
from app.sound_sources import PlaylistEntry, playlist_entries
from app.world_readouts import _world_issues

from .conftest import World
from .test_item_rules import chat, place, rule, say
from .test_item_rules_editor import Editor
from .test_sound_library import _packet, request, upload

URL = "https://example.com/{}.ogg"


def entry(
    name: str, kind: Literal["recording", "stream"] = "recording"
) -> PlaylistEntry:
    return PlaylistEntry(
        title=name.title(),
        url=URL.format(name),
        kind=kind,
        duration=2 if kind == "recording" else None,
    )


def add_playlist(world: World, sound_id: str, name: str, entries, volume=None):
    world.server.sound_library.resources[sound_id] = SoundResource(
        id=sound_id,
        name=name,
        source="link",
        kind="playlist",
        url=f"https://example.com/{sound_id}.m3u",
        entries=entries or None,
        volume=volume,
    )


def add_link(
    world: World,
    sound_id: str,
    name: str,
    kind: Literal["recording", "stream"] = "recording",
):
    world.server.sound_library.resources[sound_id] = SoundResource(
        id=sound_id,
        name=name,
        source="link",
        kind=kind,
        url=f"https://example.com/{sound_id}",
    )


def play(sound: str, mode: str = "random", volume: int = 100) -> dict:
    return {
        "kind": "play_sound",
        "args": {"sound": sound, "mode": mode, "volume": volume},
    }


def played(world: World, client) -> list[ItemUseSoundPacket]:
    return world.transport.packets_of_type(client, ItemUseSoundPacket)


async def test_playlist_purpose_offers_recordings_and_playlists_with_recordings(
    world: World,
):
    editor = world.join("Editor", permissions={LINK_PERMISSION})
    add_playlist(world, "mixed", "Mixed", [entry("live", "stream"), entry("a")])
    add_playlist(world, "radio", "Radio", [entry("live", "stream")])
    add_playlist(world, "empty", "Empty", [])
    add_link(world, "station", "Station", "stream")
    add_link(world, "tone", "Tone")

    listed = await _packet(world, editor, "list", purpose="one-shot-playlist")
    ids = {row["id"] for row in listed.sounds}
    assert {"mixed", "tone", "builtin-roll"} <= ids
    assert not ids & {"radio", "empty", "station"}
    mixed = next(row for row in listed.sounds if row["id"] == "mixed")
    assert [track["url"] for track in mixed["entries"]] == [URL.format("a")]
    # Contexts that only take a recording still never see playlists.
    recordings = await _packet(world, editor, "list", purpose="one-shot")
    assert "mixed" not in {row["id"] for row in recordings.sounds}

    add = next(row for row in listed.actions if row.id == "add_link")
    kinds = await _packet(
        world,
        editor,
        "context",
        purpose="one-shot-playlist",
        interaction=add.executor.action.model_dump(),
    )
    assert [row.id for row in kinds.view.rows] == ["recording", "playlist"]
    forged = await _packet(
        world,
        editor,
        "context",
        purpose="one-shot-playlist",
        interaction=kinds.view.rows[1].action.model_dump(),
        name="Live",
        url="https://example.com/live",
        kind="stream",
    )
    assert not forged.ok and "offered sound type" in forged.message


async def test_play_sound_offers_playlists_and_named_sources_and_refuses_others(
    world: World,
):
    owner = world.join("Owner", x=20, y=20)
    add_playlist(world, "mixed", "Mixed", [entry("a"), entry("b")])
    add_playlist(world, "radio", "Radio", [entry("live", "stream")])
    add_link(world, "station", "Station", "stream")
    item = place(
        world,
        owner,
        ruleVariables=[
            {"name": "mood", "valueType": "text", "initial": ""},
            {"name": "count", "valueType": "number", "initial": 0},
            {
                "name": "pick",
                "valueType": "list",
                "options": ["Mixed", "Dice roll"],
                "initial": "Mixed",
            },
        ],
    )
    editor = Editor(world, owner, item)
    await editor.open()
    await editor.choose("Add rule")
    await editor.choose("Add action")
    await editor.adjust("Kind", "next")
    sound = editor.row("Sound")
    assert sound.sound.purpose == "one-shot-playlist"
    assert [(insert.label, insert.value) for insert in sound.sound.inserts] == [
        ("Result", "{result}"),
        ("Variable, mood", "{var:mood}"),
        ("Variable, pick", "{var:pick}"),
    ]
    assert all(insert.tooltip for insert in sound.sound.inserts)
    assert not any(row.label.startswith("Mode") for row in editor.view.rows)

    for value in (
        "https://example.com/a.ogg",
        "/sounds/roll.ogg",
        "{actor}",
        "{result} again",
    ):
        refused = await editor.send(editor.row("Sound").action, value)
        assert not refused.ok, value
        assert refused.message == "Choose this sound from the sound library."
    number = await editor.send(editor.row("Sound").action, "{var:count}")
    assert (
        not number.ok
        and number.message == "Variable 'count' must be text or a list to name a sound."
    )
    for value in ("sound:radio", "sound:station"):
        refused = await editor.send(editor.row("Sound").action, value)
        assert not refused.ok and refused.message == (
            "Choose a recording or a playlist with declared recording lengths."
        )
    assert editor.row("Sound").label == "Sound, none"

    picked = await editor.send(editor.row("Sound").action, "sound:mixed")
    assert picked.ok and picked.message == "Mixed"
    mode = editor.row("Mode")
    assert mode.label == "Mode, random" and "Shuffle" in mode.tooltip
    assert [option.id for option in mode.field.options] == [
        "random",
        "sequential",
        "shuffle",
    ]
    await editor.choose("Mode")
    assert [option.tooltip for option in editor.view.rows] == [
        "Choose any entry each time. The same entry can repeat.",
        "Choose each entry in order, starting over after the last.",
        "Choose each entry once in random order, then start a new round.",
    ]
    await editor.send(editor.view.back)
    await editor.adjust("Mode", "next")
    await editor.send(editor.row("Sound").action, "sound:builtin-roll")
    assert not (await editor.send(mode.adjust, "next")).ok
    assert not any(row.label.startswith("Mode") for row in editor.view.rows)

    await editor.send(editor.view.back)
    assert editor.row("Then:").label == "Then: play Dice roll"
    await editor.choose("Then:")
    # Placeholders keep their usual capitals rule and are stored as offered.
    named = await editor.send(editor.row("Sound").action, "{VAR:Mood}")
    assert named.ok and named.message == "Variable, mood"
    sound = editor.row("Sound")
    assert sound.label == "Sound, Variable, mood" and sound.sound.value == "{var:mood}"
    assert editor.row("Mode").label == "Mode, sequential"
    await editor.send(editor.view.back)
    saved = await editor.choose("Save rule")
    assert saved.ok
    assert item.params["rules"][0]["actions"][0]["args"]["sound"] == "{var:mood}"
    item.params["ruleVariables"][0]["name"] = "Mood"
    await editor.choose("1.")
    await editor.choose("Edit")
    await editor.choose("Then:")
    assert editor.row("Sound").label == "Sound, Variable, Mood"
    assert editor.row("Sound").sound.value == "{var:Mood}"
    item.params["ruleVariables"] = []
    assert "widget, rule 1: Variable 'mood' is not declared." in _world_issues(
        world.server
    )


async def test_save_rule_rechecks_a_chosen_playlist_and_variable(world: World):
    owner = world.join("Owner", x=20, y=20)
    add_playlist(world, "mixed", "Mixed", [entry("a")])
    item = place(
        world,
        owner,
        ruleVariables=[{"name": "mood", "valueType": "text", "initial": ""}],
    )
    editor = Editor(world, owner, item)
    await editor.open()
    await editor.choose("Add rule")
    await editor.choose("Add action")
    await editor.adjust("Kind", "next")
    await editor.send(editor.row("Sound").action, "sound:mixed")
    await editor.send(editor.view.back)

    add_playlist(world, "mixed", "Mixed", [entry("live", "stream")])
    refused = await editor.choose("Save rule")
    assert not refused.ok and refused.message == (
        "Action 1, Sound: Choose a recording or a playlist with declared recording lengths."
    )
    assert item.params["rules"] == []

    await editor.choose("Then:")
    await editor.send(editor.row("Sound").action, "{var:mood}")
    await editor.send(editor.view.back)
    # Someone else removes the variable while this rule is open.
    item.params["ruleVariables"] = []
    item.version += 1
    stale = await editor.choose("Save rule")
    assert not stale.ok and stale.message == "Item changed. Review and retry."
    refused = await editor.choose("Save rule")
    assert not refused.ok and refused.message == (
        "Action 1, Sound: Variable 'mood' is not declared."
    )
    assert item.params["rules"] == []


async def test_save_rechecks_duplicate_playlist_selections(world: World):
    owner = world.join("Builder")
    add_playlist(world, "mixed", "Mixed", [entry("a")])
    item = place(world, owner, rules=[rule([play("sound:mixed")])])
    editor = Editor(world, owner, item)
    await editor.open()
    await editor.choose("1.")
    await editor.choose("Edit")
    await editor.choose("Add action")
    await editor.adjust("Kind", "next")
    assert (await editor.choose("Sound", "sound:mixed")).ok
    await editor.send(editor.view.back)
    add_playlist(world, "mixed", "Mixed", [])
    refused = await editor.choose("Save rule")
    assert (
        not refused.ok and "playlist with declared recording lengths" in refused.message
    )
    assert len(item.params["rules"][0]["actions"]) == 1


async def test_playlist_play_sound_picks_one_recording_each_time(
    world: World, monkeypatch
):
    owner = world.join("Owner", x=20, y=20)
    add_playlist(
        world,
        "mixed",
        "Mixed",
        [entry("a"), entry("live", "stream"), entry("b"), entry("c")],
        volume=50,
    )
    item = place(
        world,
        owner,
        rules=[
            rule(
                [
                    play("sound:mixed", "shuffle", 40),
                    play("sound:mixed", "sequential"),
                ]
            )
        ],
    )
    engine = world.server.item_runtime.rules
    stored = item.params["rules"][0]
    urls = [URL.format(name) for name in "abc"]

    # A clock that moves on between uses keeps the item under its rule budget.
    clock = [world.server.item_service.now_ms()]
    monkeypatch.setattr(world.server.item_service, "now_ms", lambda: clock[0])

    async def run(times: int) -> tuple[list[str], list[str]]:
        world.transport.clear()
        for _ in range(times):
            clock[0] += 2000
            await engine.run_rule(item, stored, owner)
        packets = played(world, owner)
        assert all(packet.itemId == item.id for packet in packets)
        return [p.sound for p in packets[0::2]], [p.sound for p in packets[1::2]]

    shuffled, sequential = await run(6)
    # Library volume 50 percent times each action's own volume.
    gains = [packet.gain for packet in played(world, owner)]
    assert gains == [0.2, 0.5] * 6
    # Each shuffle round plays every recording once and never the stream.
    assert sorted(shuffled[:3]) == sorted(shuffled[3:]) == urls
    assert sequential == urls * 2
    _, sequential = await run(1)
    assert sequential == urls[:1]

    # Volume is not part of the list, so its place is kept.
    library = world.server.sound_library
    library.resources["mixed"] = library.resources["mixed"].model_copy(
        update={"volume": None}
    )
    _, sequential = await run(1)
    assert sequential == [urls[1]]
    assert played(world, owner)[1].gain is None

    # Reordering the playlist starts over at its new first recording.
    add_playlist(world, "mixed", "Mixed", [entry("c"), entry("b"), entry("a")])
    _, sequential = await run(1)
    assert sequential == [urls[2]]

    # Seeing an empty playlist forgets its place even if the old tracks return.
    add_playlist(world, "mixed", "Mixed", [])
    assert await run(1) == ([], [])
    add_playlist(world, "mixed", "Mixed", [entry("c"), entry("b"), entry("a")])
    _, sequential = await run(1)
    assert sequential == [urls[2]]

    # Reset forgets the place, like a Pick's.
    editor = Editor(world, owner, item)
    await editor.variables()
    await editor.choose("Reset")
    shuffled, sequential = await run(2)
    assert sequential == [urls[2], urls[1]]

    # Editing the rule's actions starts over too.
    edited = [
        {**stored, "actions": [*stored["actions"], say("done", "actor")]},
    ]
    await world.server.item_runtime.edit_authored_params(owner, item, {"rules": edited})
    stored = item.params["rules"][0]
    _, sequential = await run(1)
    assert sequential == [urls[2]]


async def test_rule_choices_are_independent_of_each_other_and_the_radio(world: World):
    owner = world.join("Owner", x=20, y=20)
    add_playlist(world, "mixed", "Mixed", [entry("a"), entry("b"), entry("c")])
    radio = place(
        world,
        owner,
        "radio_station",
        emitSound="sound:mixed",
        rules=[
            rule([play("sound:mixed", "sequential"), play("sound:mixed", "sequential")])
        ],
    )
    other = place(world, owner, rules=[rule([play("sound:mixed", "sequential")])])
    playback = world.server.item_runtime.playback
    before = playback.source(radio, 1000)
    assert before and before.url == URL.format("a")
    engine = world.server.item_runtime.rules

    world.transport.clear()
    await engine.run_rule(radio, radio.params["rules"][0], owner)
    await engine.run_rule(radio, radio.params["rules"][0], owner)
    await engine.run_rule(other, other.params["rules"][0], owner)
    sounds = [(p.itemId, p.sound) for p in played(world, owner)]
    # Each action keeps its own place, as does each item.
    assert sounds == [
        (radio.id, URL.format("a")),
        (radio.id, URL.format("a")),
        (radio.id, URL.format("b")),
        (radio.id, URL.format("b")),
        (other.id, URL.format("a")),
    ]
    after = playback.source(radio, 1000)
    assert after == before


async def test_named_sounds_resolve_at_use_and_unusable_ones_are_skipped(
    world: World,
):
    owner = world.join("Spin", x=20, y=20)
    add_playlist(world, "mixed", "Mixed", [entry("a")])
    add_playlist(world, "radio", "Radio", [entry("live", "stream")])
    add_link(world, "tone-1", "Tone")
    add_link(world, "tone-2", "tone")

    def pick(choice: str) -> dict:
        return {"kind": "pick_random", "args": {"choices": choice}}

    item = place(
        world,
        owner,
        ruleVariables=[{"name": "mood", "valueType": "text", "initial": "MIXED"}],
        rules=[
            rule(
                [
                    play("{var:mood}"),
                    pick("sound:builtin-roll"),
                    play("{result}"),
                    pick("Tone"),
                    play("{result}"),
                    pick("Radio"),
                    play("{result}"),
                    pick("https://example.com/a.ogg"),
                    play("{result}"),
                    pick("builtin-roll"),
                    play("{result}"),
                    play("sound:gone"),
                    play("https://example.com/a.ogg"),
                    play("{actor}"),
                    say("after", "actor"),
                ]
            )
        ],
    )
    world.transport.clear()
    trace = await world.server.item_runtime.rules.run_rule(
        item, item.params["rules"][0], owner
    )
    outcomes = [line.rsplit(": ", 1)[1] for line in trace]
    assert outcomes[0::2][:6] == [
        "done.",
        "done.",
        "skipped, several sounds are named Tone.",
        "skipped, Radio has no recordings with a declared length.",
        "skipped, no sound is named https://example.com/a.ogg.",
        "skipped, no sound is named builtin-roll.",
    ]
    assert outcomes[11:] == [
        "skipped, the sound is not in the library.",
        "skipped, the sound is not in the library.",
        "skipped, Choose this sound from the sound library.",
        "done.",
    ]
    assert [p.sound for p in played(world, owner)] == [
        URL.format("a"),
        "/sounds/roll.ogg",
    ]
    assert chat(world, owner)[-1] == "after"


async def test_playlist_uses_follow_replace_all_and_world_issues(world: World):
    editor = world.join("Editor", x=20, y=20)
    add_playlist(world, "mixed", "Mixed", [entry("a")])
    add_playlist(world, "other", "Other", [entry("b")])
    add_playlist(world, "radio", "Radio", [entry("live", "stream")])
    add_link(world, "station", "Station", "stream")
    add_link(world, "tone", "Tone")
    item = place(
        world,
        editor,
        emitSound="sound:mixed",
        rules=[rule([play("sound:mixed")])],
    )
    item.title = "Bell"
    place(world, editor, rules=[rule([play("{result}")])])

    managed = await request(world, editor, "list", purpose="manage")
    counts = {row["id"]: row.get("useCount") for row in managed.sounds}
    assert counts["mixed"] == 2 and counts["other"] == 0

    opened = await _packet(
        world,
        editor,
        "context",
        interaction=next(
            row for row in managed.resourceActions["mixed"] if row.id == "replace_all"
        ).executor.action.model_dump(),
    )
    choices = {row.id: row for row in opened.view.rows}
    # The rule takes playlists with recordings and the radio takes streams;
    # only what both can play is offered.
    assert {"other", "tone", "builtin-roll"} <= choices.keys()
    assert not choices.keys() & {"radio", "station", "mixed"}

    add_playlist(world, "other", "Other", [entry("live", "stream")])
    stale = await _packet(
        world,
        editor,
        "context",
        interaction=choices["other"].action.model_dump(),
    )
    assert not stale.ok and stale.message == (
        "Choose a recording or a playlist with declared recording lengths."
    )
    assert item.params["rules"][0]["actions"][0]["args"]["sound"] == "sound:mixed"

    add_playlist(world, "other", "Other", [entry("b")])
    replaced = await _packet(
        world,
        editor,
        "context",
        interaction=choices["other"].action.model_dump(),
    )
    assert replaced.ok
    assert item.params["rules"][0]["actions"][0]["args"]["sound"] == "sound:other"
    assert item.params["emitSound"] == "sound:other"

    # A playlist that loses its recordings is a fixable world issue.
    assert not any("Other" in issue for issue in _world_issues(world.server))
    add_playlist(world, "other", "Other", [entry("live", "stream")])
    assert (
        "Bell, rule 1. Other has no recordings with a declared length."
        in _world_issues(world.server)
    )


async def test_replace_playlist_updates_linked_definition_once_and_survives_restore(
    world: World,
):
    from app.item_definitions import ItemDefinition

    editor = world.join("Editor")
    add_playlist(world, "first", "First", [entry("a")])
    add_playlist(world, "second", "Second", [entry("b")])
    items = world.server.item_service
    original = place(
        world, editor, emitSound="sound:first", rules=[rule([play("sound:first")])]
    )
    linked = place(world, editor)
    definition = ItemDefinition.from_item(original)
    items.attach_definition(original, definition)
    items.attach_definition(linked, definition)

    result = await request(
        world, editor, "replace_all", soundId="first", replacementId="second"
    )
    assert result.ok and result.message == "Replaced 4 sound assignments."
    items.restore_state(items.dump_state())
    for instance in (items.items[original.id], items.items[linked.id]):
        assert instance.params["emitSound"] == "sound:second"
        assert (
            instance.params["rules"][0]["actions"][0]["args"]["sound"] == "sound:second"
        )
        assert instance.definitionRevision == definition.revision + 1


async def test_replacing_a_rule_sound_stops_a_wait_and_resets_action_memory(
    world: World,
):
    from .test_item_rules import use

    editor = world.join("Editor", x=20, y=20)
    add_playlist(world, "first", "First", [entry("a")])
    add_playlist(world, "second", "Second", [entry("b")])
    pick = {
        "kind": "pick_random",
        "args": {"choices": "Red, Blue", "mode": "sequential"},
    }
    wait = {"kind": "wait", "args": {"seconds": 1}}
    item = place(
        world,
        editor,
        rules=[rule([pick, say("{result}", "actor"), wait, play("sound:first")])],
    )

    async def replace_while_waiting(_seconds):
        if item.params["rules"][0]["actions"][-1]["args"]["sound"] == "sound:first":
            await request(
                world, editor, "replace_all", soundId="first", replacementId="second"
            )

    world.server.item_runtime.rules.sleep = replace_while_waiting
    world.transport.clear()
    await use(world, editor, item)
    assert chat(world, editor)[-1] == "Red"
    assert not played(world, editor)

    world.transport.clear()
    await world.server.item_runtime.rules.run_rule(
        item, item.params["rules"][0], editor
    )
    assert chat(world, editor)[-1] == "Red"
    assert [p.sound for p in played(world, editor)] == [URL.format("b")]


async def test_new_playlists_need_timed_recordings_before_publication(
    make_world, tmp_path, monkeypatch
):
    world = make_world(state_file=tmp_path / "items.json")
    editor = world.join("Builder")
    data = b"https://radio.example/live.mp3\n#EXTINF:-1,Live\nhttps://audio.example/live.ogg"
    monkeypatch.setattr(
        "app.sound_library.probe_sound", lambda url, kind: (url, playlist_entries(data))
    )
    linked = await request(
        world,
        editor,
        "add_link",
        purpose="one-shot-playlist",
        name="Radio",
        kind="playlist",
        url="https://example.com/radio.m3u",
    )
    uploaded = await upload(
        world, editor, data, filename="Radio.m3u", purpose="one-shot-playlist"
    )
    for result in (linked, uploaded):
        assert (
            not result.ok
            and result.message
            == "Choose a recording or a playlist with declared recording lengths."
        )
    assert not world.server.sound_library.resources
    assert (
        await upload(world, editor, data, filename="Radio.m3u", purpose="manage")
    ).ok


async def test_dynamic_playlists_keep_separate_sequences_and_shuffle_rounds(
    world: World,
):
    owner = world.join("Builder")
    for sound in ("birds", "pets"):
        add_playlist(
            world, sound, sound.title(), [entry(sound + "1"), entry(sound + "2")]
        )
    pick = {
        "kind": "pick_random",
        "args": {"mode": "sequential", "choices": "Birds, Pets"},
    }
    item = place(
        world,
        owner,
        rules=[
            rule([pick, play("{result}", "sequential"), play("{result}", "shuffle")])
        ],
    )
    world.transport.clear()
    for _ in range(4):
        await world.server.item_runtime.rules.run_rule(
            item, item.params["rules"][0], owner
        )
    sounds = [p.sound for p in played(world, owner)]
    assert sounds[::2] == [
        URL.format(v) for v in ("birds1", "pets1", "birds2", "pets2")
    ]
    assert sorted(sounds[1::2]) == sorted(sounds[::2])

    # Losing Birds must preserve the next Pets track under the same actions.
    world.transport.clear()
    for turn in range(4):
        if turn == 2:
            add_playlist(world, "birds", "Birds", [])
        await world.server.item_runtime.rules.run_rule(
            item, item.params["rules"][0], owner
        )
    heard = [p.sound for p in played(world, owner)]
    assert heard[::2] == [URL.format(v) for v in ("birds1", "pets1", "pets2")]
    assert sorted(heard[3::2]) == [URL.format("pets1"), URL.format("pets2")]


async def test_random_draw_ignores_streams_and_entries_without_lengths(
    world: World, monkeypatch
):
    owner = world.join("Builder")
    entries = playlist_entries(
        b"#EXTINF:2,One\nhttps://example.com/a.ogg\n#EXTINF:3,Two\nhttps://example.com/b.ogg\nhttps://radio.example/live.mp3\nhttps://example.com/live"
    )
    add_playlist(world, "mix", "Mix", entries)
    item = place(world, owner, rules=[rule([play("sound:mix")])])
    monkeypatch.setattr(
        "app.item_rules.selection.random.choice", lambda choices: choices[-1]
    )
    world.transport.clear()
    await world.server.item_runtime.rules.run_rule(item, item.params["rules"][0], owner)
    assert [p.sound for p in played(world, owner)] == ["https://example.com/b.ogg"]
    assert "picks" not in item.ruleState


async def test_empty_playlist_leaves_identical_items_stackable(world: World):
    from .test_item_stacks import held, send

    owner = world.join("Owner", x=4, y=4)
    add_playlist(world, "mix", "Mix", [entry("a"), entry("b")])

    def make_item():
        item = place(world, owner, rules=[rule([play("sound:mix", "sequential")])])
        item.stackable = True
        return item

    started, empty, untouched = make_item(), make_item(), make_item()
    engine = world.server.item_runtime.rules
    await engine.run_rule(started, started.params["rules"][0], owner)
    add_playlist(world, "mix", "Mix", [])
    for item in (started, empty):
        await engine.run_rule(item, item.params["rules"][0], owner)
    for item in (started, empty, untouched):
        assert (await send(world, owner, {"type": "item_pickup", "itemId": item.id})).ok
    assert [item.quantity for item in held(world, owner)] == [3]
