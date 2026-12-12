"""Verify grid-owned playlist choices and their reset boundaries."""

import pytest
from typing import Literal

from app.one_shot_selection import OneShotSelections
from app.sound_library import SoundLibrary, SoundResource
from app.sound_sources import PlaylistEntry


def entry(
    name: str,
    *,
    kind: Literal["recording", "stream"] = "recording",
    gain: float | None = None,
):
    return PlaylistEntry(
        title=name,
        url=f"https://audio.example/{name}.ogg",
        kind=kind,
        gain=gain,
    )


def test_sequential_wraps_and_consumers_keep_independent_positions():
    choices = OneShotSelections()
    entries = [entry("a"), entry("b")]

    assert [
        choices.choose(("item", "bell"), entries, "sequential").title for _ in range(3)
    ] == ["a", "b", "a"]
    assert choices.choose(("item", "other"), entries, "sequential").title == "a"


def test_shuffle_uses_every_entry_once_before_a_new_round():
    choices = OneShotSelections()
    entries = [entry("a"), entry("b"), entry("c")]

    first_round = [
        choices.choose(("rule", "door", "rule-1", 0), entries, "shuffle").url
        for _ in entries
    ]
    assert set(first_round) == {sound.url for sound in entries}
    assert len(set(first_round)) == len(entries)
    assert choices.choose(("rule", "door", "rule-1", 0), entries, "shuffle").url in {
        sound.url for sound in entries
    }


def test_list_edits_mode_changes_and_explicit_reset_start_a_new_round():
    choices = OneShotSelections()
    entries = [entry("a"), entry("b")]
    key = ("item", "bell")
    assert choices.choose(key, entries, "sequential").title == "a"
    reordered = list(reversed(entries))
    assert choices.choose(key, reordered, "sequential").title == "b"
    assert choices.choose(key, entries, "random").title in {"a", "b"}
    choices.reset(key)
    assert choices.choose(key, entries, "sequential").title == "a"
    choices.choose(key, entries, "sequential")
    choices.choose(key, entries, "random")
    assert choices.choose(key, entries, "sequential").title == "a"


def test_empty_lists_are_rejected_and_prefix_reset_is_scoped():
    choices = OneShotSelections()
    with pytest.raises(ValueError, match="no available recordings"):
        choices.choose(("item", "bell"), [], "sequential")
    entries = [entry("a"), entry("b")]
    choices.choose(("rule", "door", "rule-1", 0), entries, "sequential")
    choices.choose(("rule", "door", "rule-2", 0), entries, "sequential")
    choices.reset_prefix(("rule", "door", "rule-1"))
    assert (
        choices.choose(("rule", "door", "rule-1", 0), entries, "sequential").title
        == "a"
    )
    assert (
        choices.choose(("rule", "door", "rule-2", 0), entries, "sequential").title
        == "b"
    )


def test_library_excludes_streams_and_combines_playlist_entry_gain():
    library = SoundLibrary(state_file=None, blob_dir=None)
    library.resources["chimes"] = SoundResource(
        id="chimes",
        name="Chimes",
        source="link",
        kind="playlist",
        volume=50,
        entries=[
            entry("first", gain=0.5),
            entry("live", kind="stream"),
        ],
    )

    eligible = library.one_shot_entries("sound:chimes")
    assert [row.title for row in eligible] == ["first"]
    assert library.resolve_one_shot("sound:chimes", eligible[0], 80) == (
        eligible[0].url,
        0.2,
    )
    assert (
        next(row for row in library.catalog("one-shot") if row["id"] == "chimes")[
            "eligibleCount"
        ]
        == 1
    )


def test_empty_playlist_is_invalid_for_one_shot_assignment():
    library = SoundLibrary(state_file=None, blob_dir=None)
    library.resources["empty"] = SoundResource(
        id="empty",
        name="Empty",
        source="link",
        kind="playlist",
        entries=[entry("live", kind="stream")],
    )

    with pytest.raises(ValueError, match="no available recordings"):
        library.validate_reference("sound:empty", continuous=False, allow_playlist=True)


def test_playlist_validation_rechecks_current_eligible_members():
    library = SoundLibrary(state_file=None, blob_dir=None)
    resource = SoundResource(
        id="chimes",
        name="Chimes",
        source="link",
        kind="playlist",
        entries=[entry("first"), entry("live", kind="stream")],
    )
    library.resources[resource.id] = resource
    library.validate_reference("sound:chimes", continuous=False, allow_playlist=True)
    assert (
        next(row for row in library.catalog("one-shot") if row["id"] == "chimes")[
            "eligibleCount"
        ]
        == 1
    )

    resource.entries = [entry("live", kind="stream")]
    with pytest.raises(ValueError, match="no available recordings"):
        library.validate_reference(
            "sound:chimes", continuous=False, allow_playlist=True
        )
    assert all(row["id"] != "chimes" for row in library.catalog("one-shot"))


async def test_empty_assigned_playlist_is_reported_as_a_world_issue(world):
    from app.sound_library_actions import resource_issues

    owner = world.join("Owner")
    world.server.sound_library.resources["empty"] = SoundResource(
        id="empty",
        name="Empty",
        source="link",
        kind="playlist",
        entries=[entry("live", kind="stream")],
    )
    item = world.server.item_service.default_item(owner, "widget")
    item.params["useSound"] = "sound:empty"
    world.server.item_service.add_item(item)

    assert any(
        "no available recordings" in issue for issue in resource_issues(world.server)
    )


async def test_item_playback_broadcasts_one_grid_choice_with_combined_gain(world):
    from app.protocol_models.audio import ItemUseSoundPacket

    actor = world.join("Actor", x=20, y=20)
    listener = world.join("Listener", x=20, y=20)
    library = world.server.sound_library
    library.resources["chimes"] = SoundResource(
        id="chimes",
        name="Chimes",
        source="link",
        kind="playlist",
        volume=50,
        entries=[entry("first", gain=0.4), entry("second")],
    )
    item = world.server.item_service.default_item(actor, "widget")

    for _ in range(2):
        assert await world.server.item_runtime.play_item_sound(
            item,
            "sound:chimes",
            80,
            selection_mode="sequential",
            selection_key=("item", item.id, "useSound"),
        )

    first = world.transport.packets_of_type(actor, ItemUseSoundPacket)
    second = world.transport.packets_of_type(listener, ItemUseSoundPacket)
    assert [packet.sound for packet in first] == [
        "https://audio.example/first.ogg",
        "https://audio.example/second.ogg",
    ]
    assert [packet.sound for packet in second] == [
        "https://audio.example/first.ogg",
        "https://audio.example/second.ogg",
    ]
    assert first[0].gain == 0.16
