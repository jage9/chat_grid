"""Verify grid-owned playlist choices and their reset boundaries."""

import pytest
from typing import Literal

from app.one_shot_selection import select_recording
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
        duration=2 if kind == "recording" else None,
        gain=gain,
    )


def test_selection_resets_on_change_and_keeps_other_consumers_independent(world):
    item = world.server.item_service.default_item(world.join("Owner"), "widget")
    entries = [entry("a"), entry("b")]

    def pick(key=None, ref="first", mode="sequential", choices=entries):
        selected, _ = select_recording(item, key, ref, choices, mode)
        return selected.title if selected else None

    assert [pick() for _ in range(3)] == ["a", "b", "a"]
    assert pick(("r1", "1")) == pick(("r1", "2")) == "a"
    assert pick(("r1", "1"), "other") == "a"
    assert pick(("r1", "1"), "first") == "a"
    assert pick(("r1", "2")) == "b"
    assert pick(choices=list(reversed(entries))) == "b"
    assert pick(mode="random") in {"a", "b"}
    assert pick() == "a"
    assert pick(choices=[]) is None
    assert pick() == "a"
    assert pick(("r1", "1")) == "b"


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


def test_playlist_one_shot_eligibility_needs_duration_or_verified_recording():
    library = SoundLibrary(state_file=None, blob_dir=None)
    verified_url = "https://audio.example/known-link"
    library.resources["verified"] = SoundResource(
        id="verified",
        name="Verified link",
        source="link",
        kind="recording",
        url=verified_url,
        duration=23,
    )
    library.resources["mix"] = SoundResource(
        id="mix",
        name="Mix",
        source="link",
        kind="playlist",
        entries=[
            PlaylistEntry(
                title="Suffix is not proof",
                url="https://audio.example/live.mp3",
                kind="recording",
            ),
            PlaylistEntry(
                title="Declared finite",
                url="https://audio.example/download?id=finite",
                kind="recording",
                duration=15,
            ),
            PlaylistEntry(
                title="Verified link",
                url=verified_url,
                kind="recording",
            ),
        ],
    )

    assert library.one_shot_seconds("sound:mix", verified_url) == 23
    assert (
        library.one_shot_seconds(
            "sound:mix", "https://audio.example/download?id=finite"
        )
        == 15
    )
    eligible = library.one_shot_entries("sound:mix")
    assert [entry.title for entry in eligible] == ["Declared finite", "Verified link"]
    assert (
        library.validate_reference("sound:mix", continuous=False, allow_playlist=True)
        is None
    )
    assert (
        next(row for row in library.catalog("one-shot") if row["id"] == "mix")[
            "eligibleCount"
        ]
        == 2
    )
    assert library.resolve_one_shot("sound:mix", eligible[1]) == (verified_url, None)

    library.resources["verified"].warning = "The audio host is unavailable."
    with pytest.raises(ValueError, match="no longer available"):
        library.validate_reference(
            "sound:verified", continuous=False, allow_playlist=True
        )
    assert [entry.title for entry in library.one_shot_entries("sound:mix")] == [
        "Declared finite"
    ]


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
