"""Play sound rules that pick one recording from a playlist or a named library sound."""

from __future__ import annotations

from typing import Literal

from app.protocol_models.audio import ItemUseSoundPacket
from app.sound_library import LINK_PERMISSION, SoundResource
from app.sound_sources import PlaylistEntry
from app.world_readouts import _world_issues

from .conftest import World
from .test_item_rules import chat, place, rule, say
from .test_item_rules_editor import Editor
from .test_sound_library import _packet, request

URL = "https://example.com/{}.ogg"


def entry(
    name: str, kind: Literal["recording", "stream"] = "recording"
) -> PlaylistEntry:
    return PlaylistEntry(title=name.title(), url=URL.format(name), kind=kind)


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
        "{var:count}",
        "{actor}",
        "{result} again",
    ):
        refused = await editor.send(editor.row("Sound").action, value)
        assert not refused.ok, value
        assert refused.message == "Choose this sound from the sound library."
    for value in ("sound:radio", "sound:station"):
        refused = await editor.send(editor.row("Sound").action, value)
        assert not refused.ok and refused.message == (
            "Choose a recording or a playlist with recordings for this sound."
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
        "Sound: Choose a recording or a playlist with recordings for this sound."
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
        "Sound: Choose this sound from the sound library."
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
    assert not refused.ok and "playlist with recordings" in refused.message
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
        "skipped, Radio has no recordings to play.",
        "skipped, no sound is named https://example.com/a.ogg.",
        "skipped, no sound is named builtin-roll.",
    ]
    assert outcomes[11:] == [
        "skipped, the sound is not in the library.",
        "skipped, the sound is not in the library.",
        "skipped, {actor} names no sound.",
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
        "Choose a recording or a playlist with recordings for this sound."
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
    assert "Bell, rule 1. Other has no recordings to play." in _world_issues(
        world.server
    )
