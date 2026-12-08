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
from app.sound_sources import SoundSourceError, SoundSourceUnavailable
from app.world_readouts import _world_issues


async def request(world, client, action, **values):
    await world.server._handle_message(
        client,
        json.dumps(
            {"type": "sound_library", "requestId": "test", "action": action, **values}
        ),
    )
    return world.transport.last_packet_of_type(client, SoundLibraryResult)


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
    removed = await request(world, editor, "remove", soundId=valid.soundId)
    assert not removed.ok and "used by 1" in removed.message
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
    assert {sound["kind"] for sound in one_shot.sounds} == {"recording"}
    ambiance = await request(world, editor, "list", purpose="ambiance")
    assert {sound["kind"] for sound in ambiance.sounds} == {"recording", "stream"}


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
    editor.permissions.clear()
    denied = await request(
        world, editor, "rename", soundId=resource.id, name="Unsaved draft"
    )
    assert (
        not denied.ok
        and denied.message == "You do not have permission to change this sound."
    )
    assert world.server.sound_library.find(resource.id).name == "Rattle"
    editor.permissions.add(UPLOAD_PERMISSION)
    renamed = await request(
        world, editor, "rename", soundId=resource.id, name="Accepted name"
    )
    assert renamed.ok and renamed.message == "Sound renamed."
    assert world.server.sound_library.find(resource.id).name == "Accepted name"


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

    removed = await request(world, editor, "remove", soundId=rattle.soundId)
    assert not removed.ok and "used by 1" in removed.message
    replaced = await request(
        world,
        editor,
        "replace_all",
        soundId=rattle.soundId,
        replacementId="builtin-roll",
    )
    assert replaced.ok and replaced.message == "Replaced 1 sound assignment."
    assert sound["args"]["sound"] == "sound:builtin-roll" and item.version > version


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
