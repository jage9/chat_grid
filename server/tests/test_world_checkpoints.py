"""Durable checkpoint transactions share all registered world datasets."""

from __future__ import annotations

import json
from pathlib import Path
from dataclasses import replace

import pytest

from app.items.types.piano.songs import PIANO_SONGS
from app.items import registry
from app.world_dataset import ItemDataset
from app.ambiance_service import AmbianceService
from app.item_catalog import ITEM_DEFINITIONS
from app.item_type_handlers import ITEM_TYPE_HANDLERS
from app.item_service import ItemService, MissingItemTypeError
from app.models import AmbianceRegion, NamedRegion, WallDoor, WallStructure
from app.region_service import RegionService
from app.structure_service import StructureService
from app.world_state import CheckpointError, WorldDataset, WorldStateStore
import app.world_state as storage


def create_store(path: Path):
    """Construct the same services against the selected durable generation."""

    store = WorldStateStore(path)
    selected = store.active_state_file()
    assert selected is not None
    items = ItemService(selected)
    structures = StructureService(
        state_file=selected.with_name("structures.json"), grid_size=50, presets={}
    )
    ambiances = AmbianceService(
        state_file=selected.with_name("ambiances.json"), grid_size=50
    )
    regions = RegionService(state_file=selected.with_name("regions.json"), grid_size=50)
    store.bind_services(items, structures, ambiances, regions)
    return store, items, structures, ambiances, regions


def install_widget_datasets(monkeypatch, *specs):
    monkeypatch.setattr(
        registry,
        "ITEM_PLUGINS",
        tuple(
            replace(plugin, datasets=specs) if plugin.type == "widget" else plugin
            for plugin in registry.ITEM_PLUGINS
        ),
    )


@pytest.fixture
def active_generation(tmp_path):
    path = tmp_path / "items.json"
    store, *_ = create_store(path)
    saved = store.capture("Original installation", "Builder")
    store.restore(saved["id"], store.fingerprint(), "Builder")
    return path, store.active_directory, saved["id"]


def test_new_dataset_is_admitted_to_active_generation_and_survives_reinstall(
    active_generation, monkeypatch
):
    path, directory, original = active_generation
    extra = ItemDataset("widget_values", PIANO_SONGS.create)
    with monkeypatch.context() as installed:
        install_widget_datasets(installed, extra)
        store, items, *_ = create_store(path)
        manifest = json.loads((directory / "manifest.json").read_text())
        assert manifest["counts"][extra.name] == 0
        assert manifest["checksums"][extra.name] == storage._digest({})
        assert json.loads((directory / extra.filename).read_text()) == {}
        with pytest.raises(CheckpointError, match="package set"):
            store.restore(original, store.fingerprint(), "Builder")
        assert store.active_directory == directory
        items.dataset(extra).songs["reading"] = {"value": 9}
        saved = store.capture("Both packages", "Builder")
        store.restore(saved["id"], store.fingerprint(), "Builder")
        selected = store.active_directory
        raw = (selected / extra.filename).read_bytes()
    without_package, *_ = create_store(path)
    without_package.save()
    with pytest.raises(CheckpointError, match="widget_values"):
        without_package.preview(saved["id"])
    assert (selected / extra.filename).read_bytes() == raw
    install_widget_datasets(monkeypatch, extra)
    _, reinstalled, *_ = create_store(path)
    assert reinstalled.dataset(extra).songs == {"reading": {"value": 9}}


def test_promised_missing_package_file_prevents_all_seeding(
    active_generation, monkeypatch
):
    path, directory, _ = active_generation
    extra = ItemDataset("widget_values", PIANO_SONGS.create)
    manifest = (directory / "manifest.json").read_bytes()
    (directory / PIANO_SONGS.filename).unlink()
    install_widget_datasets(monkeypatch, extra)
    with pytest.raises(CheckpointError, match="missing piano_songs.json"):
        create_store(path)
    assert not (directory / extra.filename).exists()
    assert (directory / "manifest.json").read_bytes() == manifest


@pytest.mark.parametrize("failure", ["widget_second.json", "manifest.json"])
def test_interrupted_admission_reuses_completed_files(
    active_generation, monkeypatch, failure
):
    path, directory, _ = active_generation
    first, second = (
        ItemDataset(name, PIANO_SONGS.create)
        for name in ("widget_first", "widget_second")
    )
    install_widget_datasets(monkeypatch, first, second)
    manifest_path = directory / "manifest.json"
    original_manifest = manifest_path.read_bytes()
    write = storage.write_json_atomic

    def interrupted(target, value):
        if target.name == failure:
            raise OSError("interrupted installation")
        write(target, value)

    with monkeypatch.context() as failed:
        failed.setattr(storage, "write_json_atomic", interrupted)
        with pytest.raises(OSError, match="interrupted"):
            create_store(path)
    assert manifest_path.read_bytes() == original_manifest
    first_path = directory / first.filename
    assert json.loads(first_path.read_bytes()) == {}
    preserved = b'{\n "reading": {"value": 12}\n}\n'
    first_path.write_bytes(preserved)
    _, items, *_ = create_store(path)
    assert first_path.read_bytes() == preserved
    assert items.dataset(first).songs == {"reading": {"value": 12}}
    assert items.dataset(second).songs == {}
    manifest = json.loads(manifest_path.read_bytes())
    assert manifest["counts"][first.name] == 1
    assert manifest["checksums"][first.name] == storage._digest(json.loads(preserved))
    assert manifest["checksums"][second.name] == storage._digest({})


def test_replaced_manifest_enforces_membership_after_sync_error(
    active_generation, monkeypatch
):
    path, directory, _ = active_generation
    extra = ItemDataset("widget_values", PIANO_SONGS.create)
    install_widget_datasets(monkeypatch, extra)
    write = storage.write_json_atomic

    def fail_after_replace(target, value):
        write(target, value)
        if target.name == "manifest.json":
            raise OSError("manifest directory sync failed")

    with monkeypatch.context() as failed:
        failed.setattr(storage, "write_json_atomic", fail_after_replace)
        with pytest.raises(OSError, match="sync failed"):
            create_store(path)
    _, loaded, *_ = create_store(path)
    assert loaded.dataset(extra).songs == {}
    (directory / extra.filename).unlink()
    with pytest.raises(CheckpointError, match="missing widget_values.json"):
        create_store(path)


def test_invalid_unclaimed_package_file_stays_untouched(active_generation, monkeypatch):
    path, directory, _ = active_generation
    first, second = (
        ItemDataset(name, PIANO_SONGS.create)
        for name in ("widget_first", "widget_second")
    )
    install_widget_datasets(monkeypatch, first, second)
    original_manifest = (directory / "manifest.json").read_bytes()
    (directory / second.filename).write_bytes(b"[]")
    with pytest.raises(CheckpointError, match="widget_second.json"):
        create_store(path)
    assert (directory / second.filename).read_bytes() == b"[]"
    assert not (directory / first.filename).exists()
    assert (directory / "manifest.json").read_bytes() == original_manifest


def test_disabling_a_package_leaves_its_legacy_dataset_untouched(tmp_path, monkeypatch):
    old = tmp_path / "piano_songs.json"
    old.write_text("existing package data", encoding="utf-8")
    monkeypatch.setattr(
        registry,
        "ITEM_PLUGINS",
        tuple(plugin for plugin in registry.ITEM_PLUGINS if plugin.type != "piano"),
    )
    store, items, *_ = create_store(tmp_path / "items.json")
    assert "piano_songs" not in store.datasets
    with pytest.raises(KeyError, match="Unregistered"):
        items.dataset(PIANO_SONGS)
    saved = store.capture("World without piano", "Builder")
    assert "piano_songs" not in saved["counts"]
    store.save()
    assert old.read_text(encoding="utf-8") == "existing package data"


def disable_package(monkeypatch, item_type):
    monkeypatch.delitem(ITEM_DEFINITIONS, item_type)
    monkeypatch.setattr(
        registry,
        "ITEM_PLUGINS",
        tuple(plugin for plugin in registry.ITEM_PLUGINS if plugin.type != item_type),
    )


def test_missing_item_type_preserves_startup_files_for_package_reinstall(
    tmp_path, make_world, monkeypatch
):
    path = tmp_path / "items.json"
    world = make_world(state_file=path)
    builder = world.connect("Builder")
    items = world.server.item_service
    for item_type in ("widget", "piano"):
        items.add_item(items.default_item(builder, item_type))
    recordings = {"lesson": {"notes": []}}
    items.dataset(PIANO_SONGS).songs.update(recordings)
    world.server.world_store.save()
    before = {f.name: f.read_bytes() for f in tmp_path.glob("*.json")}
    unopened_db = tmp_path / "missing-type.db"
    with monkeypatch.context() as unavailable:
        disable_package(unavailable, "piano")
        with pytest.raises(MissingItemTypeError, match="'piano'"):
            make_world(state_file=path, auth_db_path=unopened_db)
    assert not unopened_db.exists()
    assert {f.name: f.read_bytes() for f in tmp_path.glob("*.json")} == before
    assert not list(tmp_path.glob("*.unreadable*"))
    restored = make_world(state_file=path).server.item_service
    assert restored.dump_state() == items.dump_state()
    assert restored.dataset(PIANO_SONGS).songs == recordings


@pytest.mark.parametrize("item_type", ["piano", "clock"])
def test_checkpoint_requiring_missing_type_preserves_live_world(
    tmp_path, world, monkeypatch, item_type
):
    path = tmp_path / "items.json"
    store, items, *_ = create_store(path)
    builder = world.connect("Builder")
    dice = items.default_item(builder, "widget")
    items.add_item(dice)
    optional = items.default_item(builder, item_type)
    items.add_item(optional)
    captured = store.capture("With optional type", "Builder")
    items.remove_item(optional.id)
    store.save()
    disable_package(monkeypatch, item_type)
    live, reloaded, *_ = create_store(path)
    revision = live.fingerprint()
    with pytest.raises(CheckpointError, match=f"'{item_type}'"):
        live.preview(captured["id"])
    with pytest.raises(CheckpointError, match=f"'{item_type}'"):
        live.restore(captured["id"], revision, "Builder")
    assert live.fingerprint() == revision
    assert set(reloaded.items) == {dice.id}
    assert not live.generations.exists()


def test_missing_recording_warning_reads_staged_songs_not_live_data(tmp_path, world):
    store, items, *_ = create_store(tmp_path / "items.json")
    piano = items.default_item(world.connect("Builder"), "piano")
    piano.title = "Practice piano"
    piano.params["songId"] = "item:missing"
    items.add_item(piano)
    saved = store.capture("Missing recording", "Builder")
    songs = items.dataset(PIANO_SONGS)
    songs.songs["item:missing"] = {"notes": []}
    assert store.preview(saved["id"])["warnings"] == [
        "Missing recorded song for Practice piano."
    ]
    assert songs.songs == {"item:missing": {"notes": []}}


def test_declared_dataset_follows_the_selected_generation_and_warns(
    tmp_path, monkeypatch
):
    extra = ItemDataset(
        "widget_values",
        PIANO_SONGS.create,
        lambda data: (
            ["Review the staged value."] if "reading" in data["widget_values"] else []
        ),
    )
    monkeypatch.setattr(
        registry,
        "ITEM_PLUGINS",
        tuple(
            replace(plugin, datasets=(extra,)) if plugin.type == "widget" else plugin
            for plugin in registry.ITEM_PLUGINS
        ),
    )
    path = tmp_path / "items.json"
    store, items, *_ = create_store(path)
    values = items.dataset(extra)
    values.songs["reading"] = {"value": 7}
    saved = store.capture("With reading", "Builder")
    values.songs.clear()
    preview = store.preview(saved["id"])
    assert "Review the staged value." in preview["warnings"]
    assert not values.songs
    store.restore(saved["id"], preview["worldRevision"], "Builder")
    assert values.songs == {"reading": {"value": 7}}
    assert values.state_file == store.active_directory / "widget_values.json"
    _, reloaded, *_ = create_store(path)
    assert reloaded.dataset(extra).songs == values.songs


def test_checkpoint_uses_the_packages_staged_placement_validation(
    tmp_path, make_world, monkeypatch
):
    world = make_world(state_file=tmp_path / "items.json")
    store = world.server.world_store
    service = world.server.item_service
    item = service.default_item(world.connect("Builder"), "widget")
    item.z = -4
    service.add_item(item)
    with pytest.raises(CheckpointError, match="invalid world data"):
        store.capture("Unsupported", "Builder")

    def supported_above(candidate, geometry):
        if not geometry.contains(candidate.x, candidate.y, candidate.z + 4):
            raise ValueError("No support above this item.")

    monkeypatch.setitem(
        ITEM_TYPE_HANDLERS,
        "widget",
        replace(ITEM_TYPE_HANDLERS["widget"], hydrate_placement=supported_above),
    )
    saved = store.capture("Suspended item", "Builder")
    service.remove_item(item.id)
    revision = store.preview(saved["id"])["worldRevision"]
    store.restore(saved["id"], revision, "Builder")
    assert service.items[item.id].z == -4
    service.items[item.id].z = -3
    with pytest.raises(CheckpointError, match="invalid world data"):
        store.capture("Invalid package placement", "Builder")


def test_dataset_name_collision_fails_before_opening_any_package_file(
    tmp_path, monkeypatch
):
    opened = []

    def construct(path):
        opened.append(path)
        return PIANO_SONGS.create(path)

    collision = ItemDataset("structures", construct)
    monkeypatch.setattr(
        registry,
        "ITEM_PLUGINS",
        tuple(
            replace(plugin, datasets=(collision,))
            if plugin.type == "widget"
            else plugin
            for plugin in registry.ITEM_PLUGINS
        ),
    )
    with pytest.raises(ValueError, match="duplicated"):
        create_store(tmp_path / "items.json")
    assert not opened


def test_checkpoint_restores_all_authored_datasets_and_generation_survives_restart(
    tmp_path, world
):
    """Restore one generation including a carried piano, song, door, and region."""

    path = tmp_path / "items.json"
    store, items, structures, ambiances, regions = create_store(path)
    client = world.connect("builder", x=4, y=5)
    piano = items.default_item(client, "piano")
    piano.carrierId = "builder"
    piano.params["songId"] = "item:recording"
    items.items[piano.id] = piano
    items.dataset(PIANO_SONGS).songs["item:recording"] = {"notes": []}
    wall = WallStructure(
        id="wall",
        floorZ=0,
        orientation="horizontal",
        startX=4,
        startY=5,
        length=2,
        title="Studio",
        movementBlocked=True,
        soundTransmission=0.2,
        occlusionLowpassHz=900,
        height=40,
        preset="brick",
        doors=[
            WallDoor(
                id="door", offset=0, hasPin=True, unlockMode="keypad", isLocked=True
            )
        ],
    )
    structures.restore_state(
        [{**wall.model_dump(), "doorPins": {"door": "$argon2id$private-verifier"}}]
    )
    regions.regions["region"] = NamedRegion(
        id="region", name="Studio", startZ=0, endZ=0, startX=1, startY=1, endX=8, endY=8
    )
    ambiances.ambiances["amb"] = AmbianceRegion(
        id="amb",
        name="Waves",
        soundId="missing",
        startZ=0,
        endZ=6,
        startX=1,
        startY=1,
        endX=8,
        endY=8,
    )
    checkpoint = store.capture("Before remodeling", "builder")
    assert checkpoint["counts"] == {
        "items": 1,
        "structures": 1,
        "ambiances": 1,
        "regions": 1,
        "piano_songs": 1,
    }
    assert "private-verifier" not in json.dumps(checkpoint)
    items.items.clear()
    items.dataset(PIANO_SONGS).songs.clear()
    structures.restore_state([])
    regions.regions.clear()
    ambiances.ambiances.clear()
    preview = store.preview(checkpoint["id"])
    assert preview["changes"]["items"]["added"] == 1
    assert preview["warnings"] == ["Missing ambiance sound: missing."]
    result = store.restore(checkpoint["id"], preview["worldRevision"], "builder")
    assert result["backup"]["label"] == "Before restore"
    assert items.items[piano.id].carrierId is None
    assert structures.door_pins["door"] == "$argon2id$private-verifier"
    assert regions.regions["region"].name == "Studio"
    assert ambiances.ambiances["amb"].endZ == 6
    assert items.dataset(PIANO_SONGS).songs == {"item:recording": {"notes": []}}
    items.items[piano.id].title = "Restored piano"
    store.save()
    reloaded, loaded_items, loaded_walls, _, loaded_regions = create_store(path)
    assert loaded_items.items[piano.id].title == "Restored piano"
    assert loaded_walls.structures["wall"].doors[0].isLocked
    assert loaded_regions.regions["region"].name == "Studio"
    assert reloaded.active_state_file() != path


def test_checkpoint_restores_legacy_region_elevations_as_single_planes(tmp_path):
    path = tmp_path / "items.json"
    store, *_ = create_store(path)
    identity = store.capture("Old regions", "builder")["id"]
    directory = store.root / identity
    manifest_path = directory / "manifest.json"
    manifest = json.loads(manifest_path.read_text(encoding="utf-8"))
    bounds = dict(floorZ=-4, startX=1, startY=1, endX=2, endY=2)
    for dataset, value in (
        ("regions", {"id": "room", "name": "Room", **bounds}),
        ("ambiances", {"id": "wind", "name": "Wind", "soundId": "wind", **bounds}),
    ):
        records = [value]
        (directory / f"{dataset}.json").write_text(
            json.dumps(records), encoding="utf-8"
        )
        manifest["counts"][dataset] = 1
        manifest["checksums"][dataset] = storage._digest(records)
    manifest_path.write_text(json.dumps(manifest), encoding="utf-8")
    store, _, _, ambiances, regions = create_store(path)
    preview = store.preview(identity)
    store.restore(identity, preview["worldRevision"], "builder")
    assert regions.regions["room"].startZ == regions.regions["room"].endZ == -4
    assert ambiances.ambiances["wind"].startZ == ambiances.ambiances["wind"].endZ == -4


def test_stale_preview_and_corrupt_checkpoint_preserve_live_world(tmp_path):
    """A stale or corrupt candidate cannot publish a generation."""

    store, _, _, _, regions = create_store(tmp_path / "items.json")
    checkpoint = store.capture("Empty", "builder")
    preview = store.preview(checkpoint["id"])
    regions.regions["new"] = NamedRegion(
        id="new", name="New", startZ=0, endZ=0, startX=1, startY=1, endX=2, endY=2
    )
    with pytest.raises(CheckpointError, match=r"World changed\. Preview again\."):
        store.restore(checkpoint["id"], preview["worldRevision"], "builder")
    assert len(regions.regions) == 1
    assert store.root is not None
    (store.root / checkpoint["id"] / "regions.json").write_text("[] ", encoding="utf-8")
    (store.root / checkpoint["id"] / "regions.json").write_text(
        '[{"id":"bad"}]', encoding="utf-8"
    )
    with pytest.raises(CheckpointError):
        store.preview(checkpoint["id"])
    assert store.list_checkpoints()["checkpoints"] == []


@pytest.mark.parametrize("failure", ["dataset", "manifest", "pointer"])
def test_restore_write_failure_keeps_previous_live_generation(
    tmp_path, monkeypatch, failure
):
    """Failure before publication leaves memory and restart on the prior generation."""

    path = tmp_path / "items.json"
    store, _, _, _, regions = create_store(path)
    checkpoint = store.capture("Empty", "builder")
    regions.regions["new"] = NamedRegion(
        id="new", name="New", startZ=0, endZ=0, startX=1, startY=1, endX=2, endY=2
    )
    store.save()
    preview = store.preview(checkpoint["id"])
    write = storage.write_json_atomic

    def fail(path, payload):
        generation_file = "world-generations" in str(path)
        if generation_file and (
            (failure == "dataset" and path.name == "items.json")
            or (failure == "manifest" and path.name == "manifest.json")
            or (failure == "pointer" and path.name == "current.json")
        ):
            raise OSError("Disk full")
        write(path, payload)

    monkeypatch.setattr(storage, "write_json_atomic", fail)
    with pytest.raises(OSError, match="Disk full"):
        store.restore(checkpoint["id"], preview["worldRevision"], "builder")
    assert len(regions.regions) == 1
    assert store.generations is not None
    assert not list(store.generations.glob(".*.tmp"))
    _, _, _, _, reloaded_regions = create_store(path)
    assert len(reloaded_regions.regions) == 1


def test_new_dataset_registration_automatically_participates_in_checkpoint_and_restore(
    tmp_path,
):
    """A live dataset registration is the only required checkpoint membership hook."""

    store, *_ = create_store(tmp_path / "items.json")
    extra = {"authored": {"color": "blue"}}
    paths = []
    store.register(
        WorldDataset(
            "future",
            "future.json",
            lambda: dict(extra),
            lambda value: value,
            lambda value: (extra.clear(), extra.update(value)),
            paths.append,
            lambda: True,
        )
    )
    checkpoint = store.capture("Future", "builder")
    extra["authored"] = {"color": "red"}
    preview = store.preview(checkpoint["id"])
    assert preview["changes"]["future"]["modified"] == 1
    store.restore(checkpoint["id"], preview["worldRevision"], "builder")
    assert extra == {"authored": {"color": "blue"}}
    assert paths[-1].name == "future.json"


def test_checkpoint_listing_ignores_unpublished_capture_and_rejects_configuration_mismatch(
    tmp_path, monkeypatch
):
    """Incomplete directories remain invisible and changed grid config is rejected."""

    store, *_ = create_store(tmp_path / "items.json")
    checkpoint = store.capture("Valid", "builder")
    assert store.root is not None
    (store.root / ".unfinished.tmp").mkdir()
    assert store.list_checkpoints()["total"] == 1
    store.world_config = {"gridSize": 100, "floors": [0, 40]}
    with pytest.raises(CheckpointError):
        store.preview(checkpoint["id"])


def test_generation_missing_a_dataset_fails_closed_on_startup(tmp_path):
    """A selected generation cannot silently start as an incomplete world."""

    path = tmp_path / "items.json"
    store, *_ = create_store(path)
    checkpoint = store.capture("Valid", "builder")
    store.restore(
        checkpoint["id"], store.preview(checkpoint["id"])["worldRevision"], "builder"
    )
    assert store.active_directory is not None
    (store.active_directory / "regions.json").unlink()
    with pytest.raises(CheckpointError, match="incomplete"):
        create_store(path)


def test_listing_reuses_validated_immutable_checkpoints_until_files_change(
    tmp_path, monkeypatch
):
    """Repeated browsing does not rehash the entire checkpoint history."""

    store, *_ = create_store(tmp_path / "items.json")
    checkpoint = store.capture("First", "builder")
    calls = []
    read = store._read

    def track(identifier):
        calls.append(identifier)
        return read(identifier)

    monkeypatch.setattr(store, "_read", track)
    assert store.list_checkpoints()["total"] == 1
    assert store.list_checkpoints()["total"] == 1
    assert calls == [checkpoint["id"]]


def test_capture_failure_leaves_no_staging_directories(tmp_path, monkeypatch):
    """A failed checkpoint write does not accumulate hidden staging directories."""

    store, *_ = create_store(tmp_path / "items.json")

    def fail(path, payload):
        raise OSError("Disk full")

    monkeypatch.setattr(storage, "write_json_atomic", fail)
    with pytest.raises(OSError):
        store.capture("Failed", "builder")
    assert store.root is not None
    assert list(store.root.iterdir()) == []


@pytest.mark.parametrize("manifest", [None, [], "invalid", 42])
def test_malformed_manifest_is_rejected_by_preview_and_listing(tmp_path, manifest):
    """Every malformed manifest shape yields a controlled checkpoint error."""

    store, *_ = create_store(tmp_path / "items.json")
    checkpoint = store.capture("Valid", "builder")
    assert store.root is not None
    (store.root / checkpoint["id"] / "manifest.json").write_text(
        json.dumps(manifest), encoding="utf-8"
    )
    with pytest.raises(CheckpointError):
        store.preview(checkpoint["id"])
    assert store.list_checkpoints()["checkpoints"] == []


def test_unreadable_selector_in_readable_directory_fails_closed(tmp_path, monkeypatch):
    """An inaccessible selector cannot silently select the legacy world."""

    read = Path.read_text

    def denied(path, *args, **kwargs):
        if path.name == "current.json":
            raise PermissionError("Denied")
        return read(path, *args, **kwargs)

    monkeypatch.setattr(Path, "read_text", denied)
    with pytest.raises(CheckpointError, match="unreadable"):
        WorldStateStore(tmp_path / "items.json")


@pytest.mark.parametrize("retry_succeeds", [True, False])
def test_pointer_sync_failure_after_replace_applies_selected_complete_world(
    tmp_path, monkeypatch, retry_succeeds
):
    """A late fsync failure cannot leave running memory on the prior generation."""

    path = tmp_path / "items.json"
    store, _, _, _, regions = create_store(path)
    checkpoint = store.capture("Empty", "builder")
    regions.regions["new"] = NamedRegion(
        id="new", name="New", startZ=0, endZ=0, startX=1, startY=1, endX=2, endY=2
    )
    store.save()
    preview = store.preview(checkpoint["id"])
    write = storage.write_json_atomic

    def fail_after_replace(path, payload):
        write(path, payload)
        if path.name == "current.json":
            if not retry_succeeds:

                def failed_retry(directory):
                    raise OSError("Storage is still unavailable")

                monkeypatch.setattr(storage, "_sync_directory", failed_retry)
            raise OSError("Directory sync failed after replace")

    monkeypatch.setattr(storage, "write_json_atomic", fail_after_replace)
    result = store.restore(checkpoint["id"], preview["worldRevision"], "builder")
    assert result["durable"] is retry_succeeds
    assert regions.regions == {}
    assert create_store(path)[4].regions == {}


def test_ambiguous_generation_selector_stops_server_instead_of_resuming_mutations(
    tmp_path, monkeypatch
):
    """An unreadable pointer after a failed commit forces a process restart."""

    store, *_ = create_store(tmp_path / "items.json")
    checkpoint = store.capture("Empty", "builder")
    preview = store.preview(checkpoint["id"])
    write = storage.write_json_atomic
    read = Path.read_text

    def fail(path, payload):
        if path.name == "current.json":
            raise OSError("Commit interrupted")
        write(path, payload)

    def deny(path, *args, **kwargs):
        if path.name == "current.json":
            raise PermissionError("Selector unreadable")
        return read(path, *args, **kwargs)

    monkeypatch.setattr(storage, "write_json_atomic", fail)
    monkeypatch.setattr(Path, "read_text", deny)
    with pytest.raises(SystemExit, match="ambiguous"):
        store.restore(checkpoint["id"], preview["worldRevision"], "builder")


def legacy_checkpoint(tmp_path, world, item_type="wheel", params=None):
    """Capture a checkpoint, then store a retired item type in it."""

    path = tmp_path / "items.json"
    store, items, *_ = create_store(path)
    identifier = store.capture("Old world", "builder")["id"]
    widget = items.default_item(world.connect("builder", x=1, y=1), "widget")
    record = json.loads(widget.model_dump_json())
    write_legacy(store.root / identifier, record, item_type, params)
    return path, store.root, identifier, record


def write_legacy(directory, record, item_type, params=None):
    legacy = {**record, "type": item_type, "params": params or {"spaces": "red"}}
    (directory / "items.json").write_text(json.dumps([legacy]), encoding="utf-8")
    manifest = json.loads((directory / "manifest.json").read_text(encoding="utf-8"))
    manifest["counts"]["items"] = 1
    manifest["checksums"]["items"] = storage._digest([legacy])
    (directory / "manifest.json").write_text(json.dumps(manifest), encoding="utf-8")
    return legacy


def saved_types(directory):
    items = json.loads((directory / "items.json").read_text(encoding="utf-8"))
    return [entry["type"] for entry in items]


def listed(store):
    return [entry["id"] for entry in store.list_checkpoints()["checkpoints"]]


def test_restart_rewrites_legacy_checkpoints_in_the_current_format(tmp_path, world):
    """Checkpoints are upgraded on disk too, so the conversions can be retired (#367)."""

    path, root, identifier, record = legacy_checkpoint(
        tmp_path, world, params={"spaces": "red, blue"}
    )
    store, *_ = create_store(path)

    saved = json.loads((root / identifier / "items.json").read_text(encoding="utf-8"))
    assert [entry["type"] for entry in saved] == ["widget"]
    assert saved[0]["params"]["ruleVariables"][0]["initial"] == "red, blue"
    assert listed(store) == [identifier]
    assert saved_types(root / ".pre-migration" / identifier) == ["wheel"]

    # A current checkpoint is left alone on the next restart.
    stamp = (root / identifier / "items.json").stat().st_mtime_ns
    create_store(path)
    assert (root / identifier / "items.json").stat().st_mtime_ns == stamp

    # A later conversion keeps the oldest original as the backup.
    write_legacy(root / identifier, record, "dice", {"number": 2, "sides": 6})
    create_store(path)
    assert saved_types(root / identifier) == ["widget"]
    assert saved_types(root / ".pre-migration" / identifier) == ["wheel"]
    assert not list((root / ".migrating").iterdir())


@pytest.mark.parametrize("already_migrated", [False, True], ids=["first", "later"])
def test_failed_publication_puts_the_checkpoint_back_at_once(
    tmp_path, world, monkeypatch, already_migrated
):
    path, root, identifier, record = legacy_checkpoint(tmp_path, world)
    if already_migrated:
        create_store(path)
        write_legacy(root / identifier, record, "dice", {"number": 2, "sides": 6})
    rename = storage.os.rename

    def refuse_publication(source, target):
        if (
            Path(source) == root / ".migrating" / identifier
            and Path(target) == root / identifier
        ):
            raise PermissionError("replacement refused")
        rename(source, target)

    monkeypatch.setattr(storage.os, "rename", refuse_publication)
    store, *_ = create_store(path)

    assert listed(store) == [identifier]
    assert saved_types(root / identifier) == ["dice" if already_migrated else "wheel"]
    assert (root / ".pre-migration" / identifier).exists() is already_migrated
    assert not list((root / ".migrating").iterdir())


class Stopped(BaseException):
    """The server stopping partway through a migration."""


@pytest.mark.parametrize(
    "stop_at",
    [
        "staging",
        "staged-complete",
        "first-moved-aside",
        "later-moved-aside",
        "old-not-removed",
    ],
)
def test_restart_recovers_an_interrupted_migration(
    tmp_path, world, monkeypatch, stop_at
):
    path, root, identifier, record = legacy_checkpoint(tmp_path, world)
    if stop_at != "first-moved-aside":
        create_store(path)
        write_legacy(root / identifier, record, "dice", {"number": 2, "sides": 6})
    if stop_at == "staging":
        stale = root / ".migrating" / f".{identifier}.tmp"
        stale.mkdir(parents=True)
        (stale / "items.json").write_text("[", encoding="utf-8")
    else:
        rename, rmtree = storage.os.rename, storage.shutil.rmtree

        def stop_before_publishing(source, target):
            if Path(target) == root / identifier:
                raise Stopped
            rename(source, target)

        def stop_before_moving_aside(source, target):
            if Path(source) == root / identifier:
                raise Stopped
            rename(source, target)

        def stop_before_cleanup(target, *args, **kwargs):
            if Path(target).name.endswith(".old"):
                raise Stopped
            rmtree(target, *args, **kwargs)

        if stop_at == "old-not-removed":
            monkeypatch.setattr(storage.shutil, "rmtree", stop_before_cleanup)
        elif stop_at == "staged-complete":
            monkeypatch.setattr(storage.os, "rename", stop_before_moving_aside)
        else:
            monkeypatch.setattr(storage.os, "rename", stop_before_publishing)
        with pytest.raises(Stopped):
            create_store(path)
        monkeypatch.undo()

    store, *_ = create_store(path)

    assert listed(store) == [identifier]
    assert saved_types(root / identifier) == ["widget"]
    # The latest version is the one kept: a later dice, or the original wheel.
    wheel_spaces = [
        variable["initial"]
        for variable in json.loads(
            (root / identifier / "items.json").read_text(encoding="utf-8")
        )[0]["params"].get("ruleVariables", [])
        if variable["initial"] == "red"
    ]
    assert bool(wheel_spaces) is (stop_at == "first-moved-aside")
    assert saved_types(root / ".pre-migration" / identifier) == ["wheel"]
    assert not list((root / ".migrating").iterdir())


def test_a_removed_migrated_checkpoint_stays_removed(tmp_path, world):
    path, root, identifier, _ = legacy_checkpoint(tmp_path, world)
    create_store(path)
    storage.shutil.rmtree(root / identifier)

    store, *_ = create_store(path)

    assert listed(store) == []
    assert (root / ".pre-migration" / identifier).exists()


def test_unreadable_checkpoint_storage_does_not_stop_startup(tmp_path, monkeypatch):
    path = tmp_path / "items.json"
    store, *_ = create_store(path)
    store.capture("Old world", "builder")
    is_dir = Path.is_dir

    def locked(self):
        if self.name == "world-checkpoints":
            raise PermissionError("locked")
        return is_dir(self)

    monkeypatch.setattr(Path, "is_dir", locked)
    create_store(path)
