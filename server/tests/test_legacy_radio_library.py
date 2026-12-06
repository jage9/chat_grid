"""Register existing radio URLs in the shared library on startup and restore."""

import json
from contextlib import contextmanager

from app import world_state
from app.item_playback import ItemPlayback
from app.sound_sources import probe_sound
from app.sound_library import SoundLibrary, SoundResource, normalize_radio_sources


def seed_radio(world, url, *, title="Old radio"):
    """Create the same persisted source fields written before the shared library."""
    actor = world.join("Builder")
    radio = world.server.item_service.default_item(actor, "radio_station")
    radio.title = title
    radio.params["emitSound"] = url
    world.server.item_service.add_item(radio)
    return radio


def test_startup_migrates_old_station_urls_once_and_preserves_audio_settings(
    make_world, tmp_path
):
    path = tmp_path / "items.json"
    original = make_world(state_file=path)
    radio = seed_radio(original, "https://audio.example/live", title="Jazz radio")
    second = seed_radio(original, "https://audio.example/live")
    data = original.server.item_service.dump_state()
    for item in data:
        item["params"]["streamUrl"] = item["params"].pop("emitSound")
        item["params"].pop("emitVolume")
        item["params"]["mediaVolume"] = 73
    data[0]["params"]["emitSound"] = "none"  # The shared field existed on older radios.
    path.write_text(json.dumps(data))

    loaded = make_world(state_file=path).server
    migrated = loaded.items[radio.id]
    assert migrated.params["emitSound"].startswith("sound:radio-")
    assert migrated.params["emitVolume"] == 73
    assert loaded.items[second.id].params["emitSound"] == migrated.params["emitSound"]
    sound = loaded.sound_library.find(migrated.params["emitSound"][6:])
    assert sound and (sound.name, sound.kind, sound.url) == (
        "Jazz radio",
        "stream",
        "https://audio.example/live",
    )
    links = [
        (row["id"], row["name"])
        for row in loaded.sound_library.catalog("continuous", (False, False))
        if row["source"] == "link"
    ]
    assert links == [(sound.id, "Jazz radio")]
    restarted = make_world(state_file=path).server
    assert restarted.items[radio.id].params["emitSound"] == migrated.params["emitSound"]
    assert len(restarted.sound_library.resources) == 1
    assert (
        restarted.sound_library.resolve(migrated.params["emitSound"])
        == "https://audio.example/live"
    )


def test_migration_reuses_links_and_keeps_invalid_original_urls():
    existing = SoundResource(
        id="jazz",
        name="Existing station",
        source="link",
        kind="stream",
        url="https://audio.example/live",
    )
    records = [
        dict(
            id="a",
            type="radio_station",
            params=dict(emitSound="https://audio.example/live"),
        ),
        dict(
            id="b",
            type="radio_station",
            params=dict(emitSound="http://audio.example/live"),
        ),
        dict(
            id="c",
            type="radio_station",
            params=dict(emitSound="https://127.0.0.1/live"),
        ),
        dict(
            id="d",
            type="radio_station",
            params=dict(emitSound="https://audio.example/clip.mp3"),
        ),
    ]
    items, catalog = normalize_radio_sources(
        records, [existing.model_dump(exclude_none=True)]
    )
    assert items[0]["params"]["emitSound"] == "sound:jazz"
    assert items[1]["params"]["emitSound"].startswith("sound:radio-")
    assert items[2:3] == records[2:3]
    migrated_http = next(sound for sound in catalog if sound["url"].startswith("http:"))
    assert migrated_http["url"] == "http://audio.example/live"
    recording = next(sound for sound in catalog if sound["url"].endswith("clip.mp3"))
    assert recording["kind"] == "recording"
    assert normalize_radio_sources(items, catalog) == (items, catalog)


def test_http_radio_link_survives_catalog_restore_and_remains_playable(world):
    radio = seed_radio(world, "http://bestmidi.com:8000")
    library = world.server.sound_library
    library.migrate_radios(world.server.item_service)
    reference = world.server.items[radio.id].params["emitSound"]
    assert reference.startswith("sound:radio-")

    restored = SoundLibrary(state_file=None, blob_dir=None)
    restored.restore_state(library.dump_state())
    sound = restored.find(reference.removeprefix("sound:"))
    assert sound is not None
    assert sound.url == "http://bestmidi.com:8000"
    assert restored.resolve(reference) == "http://bestmidi.com:8000"
    projected = ItemPlayback(restored).source(world.server.items[radio.id], 1)
    assert projected is not None
    assert projected.url == "http://bestmidi.com:8000"
    assert any(
        row["id"] == sound.id and row["url"] == "http://bestmidi.com:8000"
        for row in restored.catalog("continuous", (False, False))
    )


def test_source_check_uses_validated_http_only_for_legacy_http_stations(monkeypatch):
    class Stream:
        status = 200

        def getheader(self, _name):
            return "audio/mpeg"

    @contextmanager
    def open_stream(url, *, allow_http, **_options):
        assert allow_http == url.startswith("http://")
        yield url, Stream()

    monkeypatch.setattr("app.sound_sources.open_validated_public_url", open_stream)
    for scheme in ("http", "https"):
        url = f"{scheme}://bestmidi.com:8000/live"
        assert probe_sound(url, "stream") == (url, [])


def test_old_checkpoint_materializes_the_same_library_links_during_restore(
    make_world, tmp_path, monkeypatch
):
    world = make_world(state_file=tmp_path / "items.json")
    radio = seed_radio(world, "https://audio.example/live")
    store = world.server.world_store
    with monkeypatch.context() as old:
        old.setattr(
            world_state,
            "normalize_radio_sources",
            lambda items, sounds: (items, sounds),
        )
        checkpoint = store.capture("Before library", "builder")
    world.server.item_service.remove_item(radio.id)
    preview = store.preview(checkpoint["id"])
    store.restore(checkpoint["id"], preview["worldRevision"], "builder")
    reference = world.server.items[radio.id].params["emitSound"]
    assert reference.startswith("sound:radio-")
    assert world.server.sound_library.resolve(reference) == "https://audio.example/live"
    restarted = make_world(state_file=tmp_path / "items.json").server
    assert restarted.items[radio.id].params["emitSound"] == reference
    assert restarted.sound_library.resolve(reference) == "https://audio.example/live"


def test_failed_catalog_write_leaves_legacy_radio_playable(world, monkeypatch):
    radio = seed_radio(world, "https://audio.example/live")
    library = world.server.sound_library

    def unavailable(_resources):
        raise OSError("Storage unavailable")

    with monkeypatch.context() as blocked:
        blocked.setattr(library, "_commit", unavailable)
        library.migrate_radios(world.server.item_service)
    assert radio.params["emitSound"] == "https://audio.example/live"
    assert library.resources == {}
    library.migrate_radios(world.server.item_service)
    migrated = world.server.items[radio.id]
    assert library.resolve(migrated.params["emitSound"]) == "https://audio.example/live"
