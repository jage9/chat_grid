"""Verify radio playlist order modes through the live item protocol."""

from __future__ import annotations

import json

import pytest

from app.models import ItemActionResultPacket, ItemActionsResultPacket, ItemUpsertPacket
from app.sound_library import SoundResource
from app.sound_sources import PlaylistEntry


def add_playlist(world, resource_id: str, entries: list[PlaylistEntry]) -> str:
    """Install a deterministic in-memory radio preset collection."""

    world.server.sound_library.resources[resource_id] = SoundResource(
        id=resource_id,
        name="Radio presets",
        source="upload",
        kind="playlist",
        entries=entries,
    )
    return f"sound:{resource_id}"


def add_radio(world, owner, reference: str):
    """Place an enabled radio whose playlist can be acted on by its owner."""

    radio = world.server.item_service.default_item(owner, "radio_station")
    radio.params["emitSound"] = reference
    world.server.item_service.add_item(radio)
    return radio


async def playback_action(world, client, item_id: str, action: str, revision: int):
    """Send the same revision-bound action packet as the browser client."""

    await world.server._handle_message(
        client,
        json.dumps(
            {
                "type": "item_playback_action",
                "itemId": item_id,
                "action": action,
                "expectedRevision": revision,
            }
        ),
    )
    return world.transport.last_packet_of_type(client, ItemActionResultPacket)


async def item_actions(world, client, item_id: str):
    """Request the current normal item action projection."""

    await world.server._handle_message(
        client,
        json.dumps(
            {
                "type": "item_actions",
                "requestId": f"actions-{item_id}-{len(world.transport.packets_to(client))}",
                "itemId": item_id,
            }
        ),
    )
    packet = world.transport.last_packet_of_type(client, ItemActionsResultPacket)
    return packet.items[item_id]


@pytest.mark.asyncio
async def test_radio_modes_are_mutually_exclusive_and_keep_repeat_controls(
    world, monkeypatch
):
    actor = world.join("Operator", permissions={"item.use"})
    observer = world.join("Listener", permissions={"item.use"})
    reference = add_playlist(
        world,
        "radio-modes",
        [
            PlaylistEntry(
                title=f"Entry {index}",
                url=f"https://audio.test/{index}.ogg",
                kind="recording",
            )
            for index in range(1, 4)
        ],
    )
    radio = add_radio(world, actor, reference)
    runtime = world.server.item_runtime
    initial = runtime.sound_playback(radio)
    assert initial is not None and initial.entryName == "Entry 1"

    rows = await item_actions(world, actor, radio.id)
    assert {
        "playback_next",
        "playback_previous",
        "playback_repeat",
        "playback_shuffle",
        "playback_random",
    } <= {row.id for row in rows}
    assert (
        next(row for row in rows if row.id == "playback_random").label == "Random, off"
    )

    monkeypatch.setattr("app.item_playback.random.choice", lambda choices: choices[-1])
    selected = await playback_action(
        world, actor, radio.id, "random", initial.actionRevision
    )
    assert selected.ok and selected.message == "Random on."
    heard = world.transport.last_packet_of_type(
        observer, ItemUpsertPacket
    ).item.soundPlayback
    assert heard is not None and heard.entryName == "Entry 1"
    rows = await item_actions(world, actor, radio.id)
    assert (
        next(row for row in rows if row.id == "playback_random").label == "Random, on"
    )
    assert (
        next(row for row in rows if row.id == "playback_shuffle").label
        == "Shuffle, off"
    )

    next_random = await playback_action(
        world, actor, radio.id, "next", heard.actionRevision
    )
    assert next_random.ok and next_random.message == "Selected Entry 3."
    heard = world.transport.last_packet_of_type(
        observer, ItemUpsertPacket
    ).item.soundPlayback
    assert heard is not None and heard.entryName == "Entry 3"

    shuffled = await playback_action(
        world, actor, radio.id, "shuffle", heard.actionRevision
    )
    assert shuffled.ok and shuffled.message == "Shuffle on."
    rows = await item_actions(world, actor, radio.id)
    assert (
        next(row for row in rows if row.id == "playback_random").label == "Random, off"
    )
    assert (
        next(row for row in rows if row.id == "playback_shuffle").label == "Shuffle, on"
    )

    selected = world.server.item_runtime.sound_playback(radio)
    repeated = await playback_action(
        world, actor, radio.id, "repeat", selected.actionRevision
    )
    assert repeated.ok and repeated.message == "Repeat one."


@pytest.mark.asyncio
async def test_live_radio_entry_waits_for_manual_change_and_recordings_keep_shared_offset(
    world, monkeypatch
):
    operator = world.join("Operator", permissions={"item.use"})
    late_listener = world.join("Late listener", permissions={"item.use"})
    reference = add_playlist(
        world,
        "mixed-radio",
        [
            PlaylistEntry(
                title="Live station", url="https://audio.test/live", kind="stream"
            ),
            PlaylistEntry(
                title="Recording one",
                url="https://audio.test/one.ogg",
                kind="recording",
                duration=2,
            ),
            PlaylistEntry(
                title="Recording two",
                url="https://audio.test/two.ogg",
                kind="recording",
                duration=2,
            ),
        ],
    )
    radio = add_radio(world, operator, reference)
    now = 10_000
    monkeypatch.setattr(world.server.item_service, "now_ms", lambda: now)
    initial = world.server.item_runtime.sound_playback(radio)
    assert initial is not None and initial.entryName == "Live station"
    assert initial.entryKind == "stream"

    now += 30_000
    assert not world.server.item_runtime.playback.advance_if_due(radio, now)
    still_live = world.server.item_runtime.sound_playback(radio)
    assert still_live is not None
    assert still_live.entryName == "Live station"
    assert still_live.sequence == initial.sequence

    late_projection = world.server.item_runtime.outbound_item(radio).soundPlayback
    assert late_projection is not None
    assert late_projection.sequence == initial.sequence
    assert late_projection.elapsedMs == 30_000

    changed = await playback_action(
        world, operator, radio.id, "next", still_live.actionRevision
    )
    assert changed.ok and changed.message == "Selected Recording one."
    recording = world.transport.last_packet_of_type(
        late_listener, ItemUpsertPacket
    ).item.soundPlayback
    assert recording is not None
    assert recording.entryName == "Recording one" and recording.elapsedMs == 0

    now += 1_000
    late_join = world.server.item_runtime.outbound_item(radio).soundPlayback
    assert late_join is not None
    assert late_join.sequence == recording.sequence and late_join.elapsedMs == 1_000

    now += 1_000
    assert world.server.item_runtime.playback.advance_if_due(radio, now)
    advanced = world.server.item_runtime.sound_playback(radio)
    assert advanced is not None and advanced.entryName == "Recording two"


def test_random_repeat_off_allows_repeats_then_stops_after_one_playlist_length(
    world, monkeypatch
):
    owner = world.join("Operator", permissions={"item.use"})
    reference = add_playlist(
        world,
        "random-once",
        [
            PlaylistEntry(
                title=f"Entry {index}",
                url=f"https://audio.test/{index}.ogg",
                kind="recording",
                duration=2,
            )
            for index in range(1, 4)
        ],
    )
    radio = add_radio(world, owner, reference)
    playback = world.server.item_runtime.playback
    monkeypatch.setattr("app.item_playback.random.choice", lambda choices: choices[-1])
    now = 5_000
    source = playback.source(radio, now)
    assert source is not None and source.entryName == "Entry 1"
    playback.operate(radio, "random", source.actionRevision, now)

    assert playback.advance_if_due(radio, now + 2_000)
    second = playback.source(radio, now + 2_000)
    assert second is not None and second.entryName == "Entry 3"
    assert playback.advance_if_due(radio, now + 4_000)
    third = playback.source(radio, now + 4_000)
    assert third is not None and third.entryName == "Entry 3"
    assert playback.advance_if_due(radio, now + 6_000)
    finished = playback.source(radio, now + 6_000)
    assert finished is not None and finished.url is None
    assert not playback.advance_if_due(radio, now + 20_000)


def test_random_repeat_all_keeps_advancing_finite_recordings(world, monkeypatch):
    owner = world.join("Operator", permissions={"item.use"})
    reference = add_playlist(
        world,
        "random-repeat-all",
        [
            PlaylistEntry(
                title=f"Entry {index}",
                url=f"https://audio.test/{index}.ogg",
                kind="recording",
                duration=2,
            )
            for index in range(1, 4)
        ],
    )
    radio = add_radio(world, owner, reference)
    playback = world.server.item_runtime.playback
    monkeypatch.setattr("app.item_playback.random.choice", lambda choices: choices[-1])
    now = 5_000
    source = playback.source(radio, now)
    assert source is not None
    playback.operate(radio, "random", source.actionRevision, now)
    source = playback.source(radio, now)
    playback.operate(radio, "repeat", source.actionRevision, now)
    source = playback.source(radio, now)
    playback.operate(radio, "repeat", source.actionRevision, now)

    assert playback.advance_if_due(radio, now + 2_000)
    first = playback.source(radio, now + 2_000)
    assert first is not None and first.entryName == "Entry 3"
    assert playback.advance_if_due(radio, now + 4_000)
    second = playback.source(radio, now + 4_000)
    assert second is not None and second.entryName == "Entry 3"


@pytest.mark.asyncio
async def test_random_mode_is_radio_only_and_does_not_change_emitter_timeline(world):
    owner = world.join("Operator", permissions={"item.use"})
    reference = add_playlist(
        world,
        "radio-and-emitter",
        [
            PlaylistEntry(
                title=f"Entry {index}",
                url=f"https://audio.test/{index}.ogg",
                kind="recording",
            )
            for index in range(1, 4)
        ],
    )
    radio = add_radio(world, owner, reference)
    emitter = world.server.item_service.default_item(owner, "widget")
    emitter.params["emitSound"] = reference
    world.server.item_service.add_item(emitter)
    runtime = world.server.item_runtime
    current = runtime.sound_playback(radio)
    emitter_current = runtime.sound_playback(emitter)
    assert current is not None and emitter_current is not None

    rows = await item_actions(world, owner, emitter.id)
    assert not any(row.id.startswith("playback_") for row in rows)
    for action in ("next", "previous", "repeat", "shuffle", "random"):
        result = await playback_action(
            world, owner, emitter.id, action, emitter_current.actionRevision
        )
        assert not result.ok
    assert runtime.sound_playback(emitter).sequence == emitter_current.sequence
