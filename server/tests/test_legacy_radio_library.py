"""Register existing radio URLs in the shared library on startup and restore."""

import json
from contextlib import contextmanager
from dataclasses import replace
from types import SimpleNamespace
from hashlib import sha256
import pytest

from app import world_state
from app.item_type_handlers import ITEM_TYPE_HANDLERS, _legacy_sound_link
from app.item_types import LegacySoundLink
from app.item_playback import ItemPlayback
from app.sound_sources import probe_sound
from app.sound_library import SoundLibrary, SoundResource, normalize_item_sound_links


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
    items, catalog = normalize_item_sound_links(
        records, [existing.model_dump(exclude_none=True)]
    )
    assert items[0]["params"]["emitSound"] == "sound:jazz"
    assert items[1]["params"]["emitSound"].startswith("sound:radio-")
    assert items[2:3] == records[2:3]
    migrated_http = next(sound for sound in catalog if sound["url"].startswith("http:"))
    assert migrated_http["url"] == "http://audio.example/live"
    recording = next(sound for sound in catalog if sound["url"].endswith("clip.mp3"))
    assert recording["kind"] == "recording"
    assert normalize_item_sound_links(items, catalog) == (items, catalog)


def test_another_package_can_link_its_own_field_without_a_radio(
    make_world, tmp_path, monkeypatch
):
    path = tmp_path / "items.json"
    original = make_world(state_file=path)
    actor = original.connect("Builder")
    items = original.server.item_service
    widget = items.default_item(actor, "widget")
    target = "https://audio.example/original.ogg"
    widget.params.update(useSound=target)
    # The package's own declaration names its field; others use the item's title.
    widget.params["emitSound"] = "sounds/clock.ogg"  # a local path stays as it is

    def title(record):
        record["params"]["emitSound"] = "changed while building title"
        return "Widget recording"

    items.add_item(widget)
    items.save_state()

    descriptor = LegacySoundLink("useSound", "widget", title)
    module = SimpleNamespace(DEFAULT_PARAMS=widget.params, LEGACY_SOUND_LINK=descriptor)
    monkeypatch.setitem(
        ITEM_TYPE_HANDLERS,
        "widget",
        replace(
            ITEM_TYPE_HANDLERS["widget"], legacy_sound_link=_legacy_sound_link(module)
        ),
    )
    loaded = make_world(state_file=path).server
    identifier = "widget-" + sha256(target.encode()).hexdigest()[:32]
    assert loaded.items[widget.id].params["useSound"] == f"sound:{identifier}"
    assert loaded.items[widget.id].params["emitSound"] == "sounds/clock.ogg"
    sound = loaded.sound_library.find(identifier)
    assert (sound.name, sound.kind, sound.url) == (
        "Widget recording",
        "recording",
        target,
    )
    assert (
        json.loads(path.read_text())[0]["params"]["useSound"] == f"sound:{identifier}"
    )


def test_resource_collision_and_catalog_limit_preserve_the_original_url(monkeypatch):
    target = "https://audio.example/legacy.ogg"
    records = [{"type": "radio_station", "params": {"emitSound": target}}]
    existing = [
        dict(
            id="radio-" + sha256(target.encode()).hexdigest()[:32],
            name="Existing recording",
            kind="recording",
            source="link",
            url="https://audio.example/other.ogg",
        )
    ]
    assert normalize_item_sound_links(records, existing) == (records, existing)
    monkeypatch.setattr("app.sound_library.MAX_CATALOG_BYTES", 1)
    assert normalize_item_sound_links(records, []) == (records, [])


def test_malformed_legacy_sound_declarations_fail_at_registration():
    async def async_title(record):
        return "Late title"

    class AsyncTitle:
        __call__ = staticmethod(async_title)

    for descriptor, error in (
        (LegacySoundLink("absent", "sample", str), ValueError),
        (LegacySoundLink("source", "../wrong", str), ValueError),
        (LegacySoundLink("source", "sample", async_title), TypeError),
        (LegacySoundLink("source", "sample", AsyncTitle()), TypeError),
        (LegacySoundLink("source", "sample", lambda: "wrong arity"), TypeError),
    ):
        with pytest.raises(error):
            _legacy_sound_link(
                SimpleNamespace(
                    DEFAULT_PARAMS={"source": ""}, LEGACY_SOUND_LINK=descriptor
                )
            )


def test_http_radio_link_survives_catalog_restore_and_remains_playable(world):
    radio = seed_radio(world, "http://bestmidi.com:8000")
    library = world.server.sound_library
    library.migrate_item_sound_links(world.server.item_service)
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


def test_source_check_uses_the_validated_connection_for_both_url_schemes(monkeypatch):
    class Stream:
        status = 200

        def getheader(self, _name):
            return "audio/mpeg"

    @contextmanager
    def open_stream(url, **_options):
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
            "normalize_item_sound_links",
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
        library.migrate_item_sound_links(world.server.item_service)
    assert radio.params["emitSound"] == "https://audio.example/live"
    assert library.resources == {}
    library.migrate_item_sound_links(world.server.item_service)
    migrated = world.server.items[radio.id]
    assert library.resolve(migrated.params["emitSound"]) == "https://audio.example/live"


def test_every_items_sound_links_join_the_library_named_after_the_item(
    make_world, tmp_path
):
    """Widgets and elevators kept raw links in emitSound and useSound (#386)."""
    path = tmp_path / "items.json"
    original = make_world(state_file=path)
    actor = original.connect("Builder")
    items = original.server.item_service
    shared = "https://www.dropbox.com/scl/fi/abc/Billboard.mp3?rlkey=x&dl=0"
    billboard = items.default_item(actor, "widget")
    billboard.title = "Billboard"
    billboard.params.update(emitSound=shared, useSound="https://audio.example/ding.ogg")
    copy = items.default_item(actor, "widget")
    copy.params.update(emitSound=shared)
    for item in (billboard, copy):
        items.add_item(item)
    items.save_state()
    # A legacy elevator item converts into a World Builder elevator.
    raw = json.loads(path.read_text())
    records = raw["items"] if isinstance(raw, dict) else raw
    lift = items.default_item(actor, "widget").model_copy(
        update={"type": "elevator", "title": "Lift"}
    )
    lift.params = {"floorZs": [0, 40], "emitSound": "https://audio.example/lounge.mp3"}
    records.append(lift.model_dump())
    path.write_text(json.dumps(raw))

    loaded = make_world(state_file=path).server
    library = loaded.sound_library

    def linked(item, field):
        reference = loaded.items[item.id].params[field]
        assert reference.startswith("sound:"), (field, reference)
        return library.find(reference[6:])

    assert linked(billboard, "emitSound").name == "Billboard"
    assert linked(billboard, "useSound").name == "Billboard, use sound"
    assert linked(copy, "emitSound") is linked(billboard, "emitSound")
    (car,) = loaded.elevator_service.elevators.values()
    assert car.emitSound.startswith("sound:")
    assert library.find(car.emitSound[6:]).name == "Lift"
    assert library.playable_url(library.find(car.emitSound[6:])) == (
        "https://audio.example/lounge.mp3"
    )
