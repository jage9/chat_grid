"""Exercise shared sound resources through actual grid packets and media URLs."""

import asyncio
import base64
import io
import json
import wave

from websockets.datastructures import Headers
from websockets.http11 import Request

from app.sound_library import (
    LINK_PERMISSION,
    UPLOAD_PERMISSION,
    SoundLibraryResult,
    SoundLibraryUpdate,
)
from app.sound_sources import (
    SoundSourceError,
    SoundSourceUnavailable,
    playlist_entries as parse_playlist_entries,
)
from app.world_readouts import _world_issues


async def _packet(world, client, action, **values):
    await world.server._handle_message(
        client,
        json.dumps(
            {"type": "sound_library", "requestId": "test", "action": action, **values}
        ),
    )
    return world.transport.last_packet_of_type(client, SoundLibraryResult)


async def open_sound_action(world, client, sound_id, action):
    listing = await _packet(world, client, "list", purpose="manage")
    row = next(row for row in listing.resourceActions[sound_id] if row.id == action)
    return await _packet(
        world, client, "context", interaction=row.executor.action.model_dump()
    )


async def request(world, client, action, **values):
    """Drive managed mutations through the server's currently offered actions."""
    if action not in {
        "add_link",
        "rename",
        "set_volume",
        "replace_link",
        "replace_all",
        "remove",
        "test",
    }:
        return await _packet(world, client, action, **values)
    purpose = values.get("purpose", "manage")
    listing = await _packet(world, client, "list", purpose=purpose)
    sound_id = values.get("soundId")
    if action == "add_link":
        descriptor = next(
            (entry for entry in listing.actions or [] if entry.id == "add_link"), None
        )
    else:
        descriptor = next(
            (
                entry
                for entry in (listing.resourceActions or {}).get(sound_id, [])
                if entry.id == action
            ),
            None,
        )
    if descriptor is None:
        return await _packet(world, client, action, **values)
    token = descriptor.executor.action
    opened = await _packet(
        world, client, "context", purpose=purpose, interaction=token.model_dump()
    )
    if not opened.ok or action == "test":
        return opened
    if action == "add_link":
        row = next(
            row for row in opened.view.rows if row.id == values.get("kind", "recording")
        )
        return await _packet(
            world,
            client,
            "context",
            purpose=purpose,
            interaction=row.action.model_dump(),
            name=values.get("name"),
            url=values.get("url"),
            kind=values.get("kind"),
        )
    if action in {"rename", "set_volume", "replace_link"}:
        return await _packet(
            world,
            client,
            "context",
            interaction=opened.view.submit.model_dump(),
            value=(
                str(values.get("volume"))
                if action == "set_volume"
                else values.get("name")
                if action == "rename"
                else values.get("url")
            ),
        )
    if action == "remove":
        return await _packet(
            world, client, "context", interaction=opened.view.submit.model_dump()
        )
    assert action == "replace_all"
    choice = next(
        (row for row in opened.view.rows if row.id == values.get("replacementId")),
        None,
    )
    if choice is None:
        return opened
    return await _packet(
        world, client, "context", interaction=choice.action.model_dump()
    )


def audio_bytes() -> bytes:
    buffer = io.BytesIO()
    with wave.open(buffer, "wb") as recording:
        recording.setnchannels(1)
        recording.setsampwidth(1)
        recording.setframerate(8000)
        recording.writeframes(bytes([128]) * 16)
    return buffer.getvalue()


async def upload(world, editor, data, filename="rattle.wav", **values):
    start = await request(
        world, editor, "begin_upload", name="Rattle", filename=filename, **values
    )
    assert start.ok
    sent = await request(
        world,
        editor,
        "upload_chunk",
        uploadId=start.uploadId,
        data=base64.b64encode(data).decode(),
    )
    assert sent.ok
    return await request(world, editor, "finish_upload", uploadId=start.uploadId)


async def test_audio_upload_permissions_and_base_path_delivery(make_world, tmp_path):
    world = make_world(state_file=tmp_path / "items.json", base_path="/test/")
    editor = world.join("Editor", permissions={UPLOAD_PERMISSION})
    other = world.join("Listener", permissions=set())
    view = await request(world, editor, "list")
    assert view.ok and view.canUpload and not view.canAddLink
    assert view.maxUploadBytes == 25_000_000

    data = audio_bytes()
    completed = await upload(world, editor, data)
    assert completed.ok
    snapshot = world.transport.last_packet_of_type(other, SoundLibraryUpdate)
    sound = next(row for row in snapshot.sounds if row["id"] == completed.soundId)
    assert sound["source"] == "upload" and sound["kind"] == "recording"
    url = "/test" + sound["url"]
    response = await world.server._process_http_request(None, Request(url, Headers()))
    assert response.status_code == 200 and response.body == data
    part = await world.server._process_http_request(
        None, Request(url, Headers([("Range", "bytes=0-3")]))
    )
    assert part.status_code == 206 and part.body == b"RIFF"

    start = await request(
        world, editor, "begin_upload", name="Second", filename="sound.wav"
    )
    editor.permissions.clear()
    revoked = await request(
        world,
        editor,
        "upload_chunk",
        uploadId=start.uploadId,
        data=base64.b64encode(data).decode(),
    )
    assert not revoked.ok and "permission" in revoked.message
    assert not list((tmp_path / "sound-files").glob(".upload-*"))


async def test_validation_preserves_usable_sound_and_missing_blob_becomes_issue(
    make_world, tmp_path
):
    world = make_world(state_file=tmp_path / "items.json", max_sound_upload_bytes=128)
    editor = world.join("Editor")
    valid = await upload(world, editor, audio_bytes())
    previous = world.server.sound_library.find(valid.soundId)
    invalid = await upload(world, editor, b"<html>rattle</html>", soundId=valid.soundId)
    assert not invalid.ok and world.server.sound_library.find(valid.soundId) == previous
    truncated = await upload(world, editor, audio_bytes()[:-1], soundId=valid.soundId)
    assert (
        not truncated.ok and world.server.sound_library.find(valid.soundId) == previous
    )
    start = await request(
        world, editor, "begin_upload", name="Oversize", filename="big.wav"
    )
    oversized = await request(
        world,
        editor,
        "upload_chunk",
        uploadId=start.uploadId,
        data=base64.b64encode(bytes(129)).decode(),
    )
    assert not oversized.ok and "maximum upload size" in oversized.message

    item = world.server.item_service.default_item(editor, "widget")
    item.params["useSound"] = f"sound:{valid.soundId}"
    world.server.item_service.add_item(item)
    choices = await request(
        world, editor, "list", purpose="manage", soundId=valid.soundId
    )
    assert choices.ok and all(
        sound["id"] != valid.soundId and sound["kind"] == "recording"
        for sound in choices.sounds
    )
    managed = await request(world, editor, "list", purpose="manage")
    assert "remove" not in [
        action.id for action in managed.resourceActions[valid.soundId]
    ]
    checkpoint = world.server.world_store.capture("Recording", editor.id)
    replaced = await request(
        world,
        editor,
        "replace_all",
        soundId=valid.soundId,
        replacementId="builtin-roll",
    )
    assert replaced.ok and item.params["useSound"] == "sound:builtin-roll"
    removed = await request(world, editor, "remove", soundId=valid.soundId)
    assert removed.ok
    preview = world.server.world_store.preview(checkpoint["id"])
    world.server.world_store.restore(
        checkpoint["id"], preview["worldRevision"], editor.id
    )
    assert world.server.sound_library.find(valid.soundId) == previous
    assert any(
        "Rattle needs its uploaded recording" in issue
        for issue in _world_issues(world.server)
    )


async def test_link_failures_and_upload_playlist_source_kinds(
    monkeypatch, make_world, tmp_path
):
    world = make_world(state_file=tmp_path / "items.json")
    editor = world.join("Editor", permissions={LINK_PERMISSION, UPLOAD_PERMISSION})

    def probe(url, kind):
        if url.endswith("/offline"):
            raise SoundSourceUnavailable("The audio host is temporarily unavailable.")
        if url.endswith("/private"):
            raise SoundSourceError("This link requires permission.")
        return url, []

    monkeypatch.setattr("app.sound_library.probe_sound", probe)
    private = await request(
        world,
        editor,
        "add_link",
        name="Private",
        url="https://example.com/private",
        kind="recording",
    )
    assert not private.ok and "requires permission" in private.message
    station = await request(
        world,
        editor,
        "add_link",
        name="Station",
        url="https://example.com/offline",
        kind="stream",
    )
    assert station.ok and "unavailable" in station.message
    public = await request(
        world,
        editor,
        "add_link",
        name="Dropbox",
        url="https://www.dropbox.com/scl/fi/demo/sample.wav?rlkey=shared&dl=0",
        kind="recording",
    )
    source = world.server.sound_library.find(public.soundId)
    assert source.url.endswith("?rlkey=shared&raw=1")

    playlist = await upload(
        world,
        editor,
        b"#EXTM3U\n#EXTINF:4,First\nhttps://example.com/first.mp3\nhttp://example.com:8000/station\n",
        filename="mix.m3u",
    )
    resource = world.server.sound_library.find(playlist.soundId)
    assert [(entry.kind, entry.duration) for entry in resource.entries] == [
        ("recording", 4),
        ("stream", None),
    ]
    pls = await upload(
        world,
        editor,
        b"[playlist]\nFile1=http://example.com:8000/radio.mp3\nTitle1=Radio\nLength1=-1\n",
        filename="mix.pls",
    )
    assert world.server.sound_library.find(pls.soundId).entries[0].title == "Radio"
    assert world.server.sound_library.find(pls.soundId).entries[0].kind == "stream"
    invalid = await upload(
        world, editor, b"#EXTM3U\nC:\\Music\\song.mp3\n", filename="mix.m3u"
    )
    assert not invalid.ok and "entry 2" in invalid.message
    one_shot = await request(world, editor, "list", purpose="one-shot")
    assert {sound["kind"] for sound in one_shot.sounds} == {"recording", "playlist"}
    assert (
        next(sound for sound in one_shot.sounds if sound["id"] == playlist.soundId)[
            "eligibleCount"
        ]
        == 1
    )
    ambiance = await request(world, editor, "list", purpose="ambiance")
    assert {sound["kind"] for sound in ambiance.sounds} == {
        "recording",
        "stream",
        "playlist",
    }


def test_imported_playlist_requires_duration_instead_of_filename_suffix():
    entries = parse_playlist_entries(
        b"#EXTM3U\n"
        b"https://audio.example/live.mp3\n"
        b"#EXTINF:12,Finite recording\nhttps://audio.example/download?id=one\n"
        b"#EXTINF:-1,Unknown length\nhttps://audio.example/old.ogg\n"
    )

    assert [(entry.kind, entry.duration) for entry in entries] == [
        ("stream", None),
        ("recording", 12),
        ("stream", None),
    ]


async def test_link_type_choices_are_server_authored_and_rechecked(world, monkeypatch):
    editor = world.join("Editor", permissions={LINK_PERMISSION})
    monkeypatch.setattr("app.sound_library.probe_sound", lambda url, kind: (url, []))

    async def offered(purpose):
        listing = await _packet(world, editor, "list", purpose=purpose)
        add = next(row for row in listing.actions if row.id == "add_link")
        started = await _packet(
            world,
            editor,
            "context",
            purpose=purpose,
            interaction=add.executor.action.model_dump(),
        )
        return started

    first_listing = await _packet(world, editor, "list", purpose="one-shot")
    first_add = next(row for row in first_listing.actions if row.id == "add_link")
    mismatched = await _packet(
        world,
        editor,
        "context",
        purpose="continuous",
        interaction=first_add.executor.action.model_dump(),
    )
    assert not mismatched.ok and "no longer available" in mismatched.message

    one_shot = await offered("one-shot")
    assert [row.id for row in one_shot.view.rows] == ["recording", "playlist"]
    ambiance = await offered("ambiance")
    assert [row.id for row in ambiance.view.rows] == ["recording", "stream", "playlist"]
    continuous = await offered("continuous")
    assert [row.id for row in continuous.view.rows] == [
        "recording",
        "stream",
        "playlist",
    ]

    recording = one_shot.view.rows[0]
    rejected = await _packet(
        world,
        editor,
        "context",
        purpose="one-shot",
        interaction=recording.action.model_dump(),
        name="Unexpected stream",
        url="https://example.com/live",
        kind="stream",
    )
    assert not rejected.ok and "offered sound type" in rejected.message
    assert not world.server.sound_library.resources

    accepted = await _packet(
        world,
        editor,
        "context",
        purpose="one-shot",
        interaction=recording.action.model_dump(),
        name="Short tone",
        url="https://example.com/tone",
        kind="recording",
    )
    assert (
        accepted.ok
        and world.server.sound_library.find(accepted.soundId).kind == "recording"
    )

    stream = ambiance.view.rows[1]
    editor.permissions.clear()
    revoked = await _packet(
        world,
        editor,
        "context",
        purpose="ambiance",
        interaction=stream.action.model_dump(),
        name="Station",
        url="https://example.com/live",
    )
    assert not revoked.ok and "permission" in revoked.message


async def test_replacing_an_uploaded_file_keeps_its_name_id_and_assignments(
    make_world, tmp_path
):
    world = make_world(state_file=tmp_path / "items.json")
    editor = world.join("Editor", permissions={UPLOAD_PERMISSION})
    original = await upload(world, editor, audio_bytes())
    renamed = await request(
        world, editor, "rename", soundId=original.soundId, name="Doorbell"
    )
    assert renamed.ok
    item = world.server.item_service.default_item(editor, "widget")
    item.params["useSound"] = f"sound:{original.soundId}"
    world.server.item_service.add_item(item)
    previous = world.server.sound_library.find(original.soundId)
    start = await request(
        world,
        editor,
        "begin_upload",
        filename="new.wav",
        soundId=original.soundId,
    )
    assert start.ok
    data = audio_bytes() + bytes([128]) * 8
    await request(
        world,
        editor,
        "upload_chunk",
        uploadId=start.uploadId,
        data=base64.b64encode(data).decode(),
    )
    replaced = await request(world, editor, "finish_upload", uploadId=start.uploadId)
    assert replaced.ok and replaced.soundId == original.soundId
    current = world.server.sound_library.find(original.soundId)
    assert current.name == "Doorbell" and current.blob != previous.blob
    assert item.params["useSound"] == f"sound:{original.soundId}"
    unnamed = await request(world, editor, "begin_upload", filename="new.wav")
    assert not unnamed.ok and unnamed.message == "Enter a name for the sound."


async def test_new_and_replaced_http_station_uses_the_same_library_validation(
    world, monkeypatch
):
    editor = world.join("Editor", permissions={LINK_PERMISSION})
    checked = []

    def probe(url, kind):
        checked.append(url)
        return url, []

    monkeypatch.setattr("app.sound_library.probe_sound", probe)
    url = "http://bestmidi.com:8000"
    added = await request(
        world, editor, "add_link", name="Station", url=url, kind="stream"
    )
    assert added.ok
    reference = f"sound:{added.soundId}"
    assert world.server.sound_library.resolve(reference) == url
    updated_url = f"{url}/live?channel=2"
    replaced = await request(
        world, editor, "replace_link", soundId=added.soundId, url=updated_url
    )
    assert replaced.ok
    changed = world.server.sound_library.find(added.soundId)
    assert (changed.name, changed.kind) == ("Station", "stream")
    assert (await request(world, editor, "test", soundId=added.soundId)).ok
    assert checked == [url, updated_url, updated_url]
    for invalid_url in ("file:///tmp/radio.mp3", "http://127.0.0.1/audio"):
        rejected = await request(
            world, editor, "replace_link", soundId=added.soundId, url=invalid_url
        )
        assert not rejected.ok
    assert world.server.sound_library.resolve(reference) == updated_url


async def test_retry_and_replacement_recheck_live_sound_state(
    monkeypatch, make_world, tmp_path
):
    world = make_world(state_file=tmp_path / "items.json")
    editor = world.join("Editor", permissions={LINK_PERMISSION})
    manager = world.join("Manager", permissions={LINK_PERMISSION})
    offline = True

    def probe(url, kind):
        if offline:
            raise SoundSourceUnavailable("The audio host is temporarily unavailable.")
        return "https://example.com/short-lived-redirect", []

    monkeypatch.setattr("app.sound_library.probe_sound", probe)
    source = await request(
        world,
        editor,
        "add_link",
        name="Station",
        url="https://example.com/live",
        kind="stream",
    )
    assert source.ok and "unavailable" in source.message
    offline = False
    retry = await request(world, editor, "test", soundId=source.soundId)
    assert retry.ok
    library = world.server.sound_library
    restored = make_world(state_file=tmp_path / "items.json").server.sound_library
    entry = restored.find(source.soundId)
    assert entry.warning is None
    assert entry.url == "https://example.com/live"

    probing = asyncio.Event()
    release = asyncio.Event()
    original = library._test

    async def wait_for_replacement(resource, **options):
        probing.set()
        await release.wait()
        return await original(resource, **options)

    monkeypatch.setattr(library, "_test", wait_for_replacement)
    pending = asyncio.create_task(
        request(
            world,
            editor,
            "replace_link",
            soundId=source.soundId,
            url="https://example.com/next",
        )
    )
    await asyncio.wait_for(probing.wait(), timeout=1)
    renamed = await request(
        world, manager, "rename", soundId=source.soundId, name="Current"
    )
    assert renamed.ok
    release.set()
    rejected = await pending
    assert not rejected.ok and rejected.message == "Sound changed. Review and retry."
    assert library.find(source.soundId).name == "Current"
    assert library.find(source.soundId).url == "https://example.com/live"


async def test_library_fields_and_stale_rename_use_current_permissions(
    make_world, tmp_path
):
    world = make_world(state_file=tmp_path / "items.json")
    editor = world.join("Editor", permissions={UPLOAD_PERMISSION})
    completed = await upload(world, editor, audio_bytes())
    view = await request(world, editor, "list", purpose="manage")
    fields = {field["id"]: field for field in view.fields}
    assert fields["name"] == {
        "id": "name",
        "label": "Name",
        "tooltip": "Name this sound in the shared library.",
        "valueType": "text",
        "minLength": 1,
        "maxLength": 120,
    }
    assert fields["url"]["label"] == "Public audio URL"
    assert fields["url"]["maxLength"] == 2048
    resource = world.server.sound_library.find(completed.soundId)
    assert next(row for row in view.sounds if row["id"] == resource.id)["canEdit"]
    rename_action = next(
        action for action in view.resourceActions[resource.id] if action.id == "rename"
    )
    editor.permissions.clear()
    opened = await _packet(
        world, editor, "context", interaction=rename_action.executor.action.model_dump()
    )
    denied = (
        opened
        if not opened.ok
        else await _packet(
            world,
            editor,
            "context",
            interaction=opened.view.submit.model_dump(),
            value="Unsaved draft",
        )
    )
    assert not denied.ok and "no longer available" in denied.message
    assert world.server.sound_library.find(resource.id).name == "Rattle"
    editor.permissions.add(UPLOAD_PERMISSION)
    direct = await _packet(
        world,
        editor,
        "rename",
        purpose="one-shot",
        soundId=resource.id,
        name="Untrusted",
    )
    assert not direct.ok and "current sound library menu" in direct.message
    assert world.server.sound_library.find(resource.id).name == "Rattle"
    renamed = await request(
        world, editor, "rename", soundId=resource.id, name="Accepted name"
    )
    assert renamed.ok and renamed.message == "Sound renamed."
    assert world.server.sound_library.find(resource.id).name == "Accepted name"


async def test_context_actions_submit_and_delete_confirmation_rechecks_current_use(
    make_world, tmp_path
):
    world = make_world(state_file=tmp_path / "items.json")
    editor = world.join("Editor", permissions={UPLOAD_PERMISSION})
    uploaded = await upload(world, editor, audio_bytes())
    listing = await request(world, editor, "list", purpose="manage")
    sound_id = uploaded.soundId
    assert [action.id for action in listing.resourceActions[sound_id]][:3] == [
        "test",
        "rename",
        "replace_file",
    ]
    rename = next(
        action.executor.action
        for action in listing.resourceActions[sound_id]
        if action.id == "rename"
    )
    await world.server._handle_message(
        editor,
        json.dumps(
            {
                "type": "sound_library",
                "requestId": "open",
                "action": "context",
                "interaction": rename.model_dump(),
            }
        ),
    )
    opened = world.transport.last_packet_of_type(editor, SoundLibraryResult)
    assert opened.view and opened.view.kind == "text" and opened.view.submit
    await world.server._handle_message(
        editor,
        json.dumps(
            {
                "type": "sound_library",
                "requestId": "submit",
                "action": "context",
                "interaction": opened.view.submit.model_dump(),
                "value": "New name",
            }
        ),
    )
    renamed = world.transport.last_packet_of_type(editor, SoundLibraryResult)
    assert renamed.ok and world.server.sound_library.find(sound_id).name == "New name"
    stale = await _packet(
        world,
        editor,
        "context",
        interaction=opened.view.submit.model_dump(),
        value="Older draft",
    )
    assert not stale.ok and stale.message == "Sound changed. Review and retry."
    assert world.server.sound_library.find(sound_id).name == "New name"

    listing = await request(world, editor, "list", purpose="manage")
    remove = listing.resourceActions[sound_id][-1].executor.action
    await world.server._handle_message(
        editor,
        json.dumps(
            {
                "type": "sound_library",
                "requestId": "delete-open",
                "action": "context",
                "interaction": remove.model_dump(),
            }
        ),
    )
    confirmation = world.transport.last_packet_of_type(editor, SoundLibraryResult)
    assert confirmation.view and confirmation.view.kind == "confirm"
    item = world.server.item_service.default_item(editor, "widget")
    item.params["useSound"] = f"sound:{sound_id}"
    world.server.item_service.add_item(item)
    await world.server._handle_message(
        editor,
        json.dumps(
            {
                "type": "sound_library",
                "requestId": "delete-yes",
                "action": "context",
                "interaction": confirmation.view.submit.model_dump(),
            }
        ),
    )
    refused = world.transport.last_packet_of_type(editor, SoundLibraryResult)
    assert not refused.ok and "used by 1" in refused.message
    assert world.server.sound_library.find(sound_id) is not None


async def test_rule_sounds_count_as_uses_and_follow_replace_all(make_world, tmp_path):
    world = make_world(state_file=tmp_path / "items.json")
    editor = world.join("Editor")
    rattle = await upload(world, editor, audio_bytes())
    item = world.server.item_service.default_item(editor, "widget")
    item.title = "Bell"
    sound = {"kind": "play_sound", "args": {"sound": f"sound:{rattle.soundId}"}}
    item.params["rules"] = [
        {
            "id": "r1",
            "enabled": True,
            "when": {"kind": "used"},
            "conditions": [],
            "actions": [sound],
            "cooldownMs": 0,
            "authorId": editor.user_id,
        }
    ]
    world.server.item_service.add_item(item)
    version = item.version

    managed = await request(world, editor, "list", purpose="manage")
    assert "remove" not in [
        action.id for action in managed.resourceActions[rattle.soundId]
    ]
    replaced = await request(
        world,
        editor,
        "replace_all",
        soundId=rattle.soundId,
        replacementId="builtin-roll",
    )
    assert replaced.ok and replaced.message == "Replaced 1 sound assignment."
    assert (
        item.params["rules"][0]["actions"][0]["args"]["sound"] == "sound:builtin-roll"
    )
    assert item.version > version
    assert sound["args"]["sound"] == f"sound:{rattle.soundId}"


async def test_library_volume_scales_every_play_of_the_sound(make_world, tmp_path):
    from app.protocol_models.audio import ItemUseSoundPacket

    world = make_world(state_file=tmp_path / "items.json")
    editor = world.join("Editor")
    rattle = await upload(world, editor, audio_bytes())
    reference = f"sound:{rattle.soundId}"

    refused = await request(
        world, editor, "set_volume", soundId=rattle.soundId, volume=150
    )
    assert not refused.ok and refused.message == "Volume must be 0 to 100 percent."
    changed = await request(
        world, editor, "set_volume", soundId=rattle.soundId, volume=40
    )
    assert changed.ok and changed.message == "Volume set to 40 percent."
    listed = await request(world, editor, "list")
    assert [row["volume"] for row in listed.sounds if row["id"] == rattle.soundId] == [
        40
    ]

    item = world.server.item_service.default_item(editor, "widget")
    item.params["useSound"] = reference
    item.params["emitSound"] = reference
    item.params["rules"] = [
        {
            "id": "r1",
            "enabled": True,
            "when": {"kind": "used"},
            "conditions": [],
            "actions": [
                {"kind": "play_sound", "args": {"sound": reference, "volume": 50}}
            ],
            "cooldownMs": 0,
            "authorId": editor.user_id,
        }
    ]
    world.server.item_service.add_item(item)
    world.transport.clear()
    await world.server._handle_message(
        editor, json.dumps({"type": "item_use", "itemId": item.id})
    )
    await world.server.item_runtime.rules.settle()

    gains = [
        packet.gain
        for packet in world.transport.packets_of_type(editor, ItemUseSoundPacket)
    ]
    assert gains == [0.4, 0.2]
    playback = world.server.item_runtime.playback.source(item, 0)
    assert playback is not None and playback.gain == 0.4


async def test_compose_playlist_with_either_grant_and_recheck_stale_editor(
    make_world, tmp_path
):
    from app.sound_library import SoundResource
    from app.sound_library_actions import used_resources

    world = make_world(state_file=tmp_path / "items.json")
    editor = world.join("Editor", permissions={UPLOAD_PERMISSION})
    manager = world.join("Manager", permissions={LINK_PERMISSION})
    library = world.server.sound_library
    file_id = (await upload(world, editor, audio_bytes())).soundId
    library.resources["bell"] = SoundResource(
        id="bell",
        name="Bell",
        kind="recording",
        source="link",
        url="https://example.org/bell.mp3",
        duration=2,
        volume=50,
    )

    async def act(actor, view, key, value=None):
        action = (
            view.submit
            if key == "submit"
            else next(row.action for row in view.rows if row.id == key)
        )
        return await _packet(
            world, actor, "context", interaction=action.model_dump(), value=value
        )

    listing = await _packet(world, editor, "list")
    new = next(row for row in listing.actions if row.id == "playlist")
    opened = await _packet(
        world, editor, "context", interaction=new.executor.action.model_dump()
    )
    draft = await act(editor, opened.view, "submit", "Chimes")
    for key in (file_id, "bell"):
        choices = await act(editor, draft.view, "add")
        draft = await act(editor, choices.view, key)
    menu = await act(editor, draft.view, "entry:1")
    draft = await act(editor, menu.view, "up")
    assert not any(s.kind == "playlist" for s in library.resources.values())
    saved = await act(editor, draft.view, "save")
    assert saved.ok, saved.message
    identifier = saved.soundId
    assert library.find(identifier).members == ["bell", file_id]
    assert used_resources(world.server)[file_id]
    item = world.server.item_service.default_item(editor, "widget")
    item.params["useSound"] = f"sound:{identifier}"
    world.server.item_service.add_item(item)
    library.resources["live"] = SoundResource(
        id="live",
        name="Live",
        kind="stream",
        source="link",
        url="https://example.org/live",
    )
    editing = await open_sound_action(world, manager, identifier, "playlist")
    choices = await act(manager, editing.view, "add")
    draft = await act(manager, choices.view, "live")
    for _ in range(2):
        menu = await act(manager, draft.view, "entry:0")
        draft = await act(manager, menu.view, "remove")
    refused = await act(manager, draft.view, "save")
    assert not refused.ok and "recording" in refused.message
    assert library.find(identifier).members == ["bell", file_id]
    snapshot = library.dump_state()
    library.restore_state(snapshot)
    entries = library.playlist_entries(library.find(identifier))
    assert entries[0].title == "Bell" and entries[0].gain == 0.5
    assert entries[1].url == library.resolve("sound:" + file_id)
    assert not (await act(editor, draft.view, "save")).ok
    review = await open_sound_action(world, manager, identifier, "playlist")
    assert review.view.rows[0].label.endswith("Bell")
    menu = await act(manager, review.view, "entry:0")
    changed = await act(manager, menu.view, "remove")
    await request(world, editor, "rename", soundId=identifier, name="New name")
    assert not (await act(manager, changed.view, "save")).ok
    assert library.find(identifier).members == ["bell", file_id]
    edit = await open_sound_action(world, manager, identifier, "playlist")
    manager.permissions.clear()
    assert not (await act(manager, edit.view, "save")).ok
    assert not (
        await _packet(world, manager, "context", interaction={"id": "playlist"})
    ).ok
    assert (
        next(row for row in library.dump_state() if row["id"] == identifier)["name"]
        == "New name"
    )
    listing = await _packet(world, editor, "list")
    assert "remove" not in {row.id for row in listing.resourceActions[file_id]}
    replaced = await request(
        world, editor, "replace_all", soundId=file_id, replacementId="builtin-roll"
    )
    assert replaced.ok and "1 sound assignment" in replaced.message
    assert library.find(identifier).members == ["bell", "builtin-roll"]
    assert (await request(world, editor, "remove", soundId=file_id)).ok
    library.restore_state(snapshot)
    assert any(
        "Chimes" in issue and "uploaded recording" in issue
        for issue in _world_issues(world.server)
    )
    assert [
        entry.title for entry in library.playlist_entries(library.find(identifier))
    ] == ["Bell"]
