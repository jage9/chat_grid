"""Own the grid's named sound resources, upload sessions, and backing files."""

from __future__ import annotations

import asyncio
import base64
import binascii
from collections.abc import Callable, Mapping
from copy import deepcopy
from dataclasses import dataclass
from hashlib import sha256
import json
import logging
import os
from pathlib import Path, PurePath
import re
import time
from typing import TYPE_CHECKING, Any, Literal
from types import MappingProxyType
from uuid import uuid4
from urllib.parse import urlsplit

from pydantic import BaseModel, Field
from .item_types import LegacySoundLink
from .protocol_models.library import SoundLibraryRequest as SoundLibraryRequest
from .protocol_models.library import (
    MAX_CHUNK_BYTES as MAX_CHUNK_BYTES,
    MAX_SOUND_NAME_LENGTH,
    SoundLibraryResult as SoundLibraryResult,
    SoundLibraryUpdate as SoundLibraryUpdate,
)

from .sound_sources import (
    MAX_PLAYLIST_BYTES,
    MAX_URL_LENGTH,
    RECORDING_SUFFIXES,
    PlaylistEntry,
    SoundKind,
    SoundSourceError,
    SoundSourceUnavailable,
    inspect_upload,
    playlist_entries,
    probe_sound,
    public_sound_url,
)
from .state_files import read_state_text, set_aside_unreadable, write_json_atomic


LINK_PERMISSION = "world.sound.link"
UPLOAD_PERMISSION = "world.sound.upload"
if TYPE_CHECKING:
    from .item_service import ItemService

DEFAULT_UPLOAD_BYTES = 25_000_000
MAX_CATALOG_BYTES = 512_000
UPLOAD_TIMEOUT = 300
LOGGER = logging.getLogger("chgrid.server.sounds")
BUILTIN_RECORDINGS = {
    "clock": "Clock tick",
    "curtain": "Curtain",
    "door_close": "Door close",
    "door_open": "Door open",
    "elevator_close": "Elevator close",
    "elevator_down": "Elevator down",
    "elevator_inside": "Elevator interior",
    "elevator_open": "Elevator open",
    "elevator_up": "Elevator up",
    "fence": "Fence",
    "glass": "Glass",
    "roll": "Dice roll",
    "spin": "Spin",
    "teleport": "Teleport arrival",
    "teleport_start": "Teleport departure",
    "travelator_entrance": "Travelator entrance",
    "travelator_slide": "Travelator slide",
    "travelator_start": "Travelator start",
    "wall": "Wall",
    "whirr": "Whirr",
    "whiteboard": "Whiteboard",
}


class SoundResource(BaseModel):
    """A stable ID and its current playable source."""

    id: str = Field(pattern=r"^[a-z0-9][a-z0-9_-]{0,95}$")
    name: str = Field(min_length=1, max_length=MAX_SOUND_NAME_LENGTH)
    source: Literal["builtin", "link", "upload"]
    kind: SoundKind
    url: str | None = Field(default=None, max_length=MAX_URL_LENGTH)
    entries: list[PlaylistEntry] | None = None
    warning: str | None = None
    duration: float | None = Field(default=None, gt=0, allow_inf_nan=False)
    blob: str | None = Field(default=None, pattern=r"^[0-9a-f]{64}$")
    mime: str | None = None
    # Percent; None is full volume, so saves of untouched sounds stay unchanged.
    volume: int | None = Field(default=None, ge=0, le=100)


def normalize_item_sound_links(
    items: list[dict], sounds: list[dict]
) -> tuple[list[dict], list[dict]]:
    """Register package-declared audio URLs without contacting their hosts."""
    # Packet models import this module before the static item handlers are built.
    from .item_type_handlers import ITEM_TYPE_HANDLERS

    resources = {entry["id"]: SoundResource.model_validate(entry) for entry in sounds}
    by_url = {
        public_sound_url(resource.url): resource.id
        for resource in resources.values()
        if resource.source == "link" and resource.url
    }
    normalized = list(items)
    for index, original in enumerate(items):
        # Retired types, such as legacy elevators, still carry the shared fields.
        handler = ITEM_TYPE_HANDLERS.get(original["type"])
        declared = handler.legacy_sound_link if handler is not None else None
        links = [declared] if declared is not None else []
        links += [
            link
            for link in ITEM_SOUND_LINKS
            if declared is None or link.parameter != declared.parameter
        ]
        for link in links:
            normalized[index] = _link_item_sound(
                normalized[index], link, resources, by_url
            )
    return normalized, [
        resource.model_dump(exclude_none=True) for resource in resources.values()
    ]


def _item_title(suffix: str) -> Callable[[Mapping[str, Any]], str]:
    return lambda item: f"{item.get('title') or item.get('type', 'Item')}{suffix}"


# Every item's own sound fields; a type's declared link names its field instead.
ITEM_SOUND_LINKS = (
    LegacySoundLink("emitSound", "item", _item_title("")),
    LegacySoundLink("useSound", "item", _item_title(", use sound")),
)


def _link_item_sound(
    original: dict,
    link: LegacySoundLink,
    resources: dict[str, SoundResource],
    by_url: dict[str, str],
) -> dict:
    """Point one item field at a link resource, registering it in `resources`."""
    reference = str(original.get("params", {}).get(link.parameter, "")).strip()
    if not reference or reference.startswith("sound:"):
        return original
    try:
        url = public_sound_url(reference)
    except SoundSourceError:
        return original
    identifier = by_url.get(url)
    if identifier is None:
        identifier = link.id_prefix + "-" + sha256(url.encode()).hexdigest()[:32]
        if identifier in resources:
            return original
        resource = SoundResource(
            id=identifier,
            name=link.title(MappingProxyType(deepcopy(original)))[
                :MAX_SOUND_NAME_LENGTH
            ],
            source="link",
            kind="recording"
            if urlsplit(url).path.lower().endswith(RECORDING_SUFFIXES)
            else "stream",
            url=url,
        )
        try:
            SoundLibrary._validate_size({**resources, identifier: resource})
        except SoundSourceError:
            return original
        resources[identifier] = resource
        by_url[url] = identifier
    return {
        **original,
        "params": {**original["params"], link.parameter: f"sound:{identifier}"},
    }


@dataclass
class _Upload:
    owner: str
    filename: str
    name: str
    path: Path
    previous: SoundResource | None
    updated: float
    size: int = 0


class SoundLibrary:
    """Manage validated resources and their optional content-addressed uploads."""

    def __init__(
        self,
        *,
        state_file: Path | None,
        blob_dir: Path | None,
        builtin_ambiances: dict[str, tuple[str, str]] | None = None,
        url_prefix: str = "/auth/session/sounds/",
        max_upload_bytes: int = DEFAULT_UPLOAD_BYTES,
        chunk_bytes: int = MAX_CHUNK_BYTES,
    ) -> None:
        """Load the current catalog and retain an external blob store for restores."""
        self.state_file = state_file
        self.blob_dir = blob_dir
        self.url_prefix = url_prefix
        self.max_upload_bytes = max_upload_bytes
        self.chunk_bytes = max(0, min(MAX_CHUNK_BYTES, chunk_bytes))
        self.builtins = {
            f"builtin-{key}": SoundResource(
                id=f"builtin-{key}",
                name=title,
                source="builtin",
                kind="recording",
                url=f"/sounds/{key}.ogg",
            )
            for key, title in BUILTIN_RECORDINGS.items()
        }
        for key, (title, url) in (builtin_ambiances or {}).items():
            identifier = f"builtin-ambiance-{key}"
            if not re.fullmatch(r"[a-z0-9][a-z0-9_-]{0,95}", identifier):
                continue
            self.builtins[identifier] = SoundResource(
                id=identifier,
                name=title,
                source="builtin",
                kind="recording",
                url=url,
            )
        self.resources: dict[str, SoundResource] = {}
        self._uploads: dict[str, _Upload] = {}
        self._probes = 0
        self._storage_unreadable = False
        if state_file is not None:
            try:
                if (contents := read_state_text(state_file)) is not None:
                    self.restore_state(json.loads(contents))
            except (OSError, ValueError) as exc:
                if not set_aside_unreadable(state_file, exc):
                    self.state_file = None
                    self.blob_dir = None
                    self._storage_unreadable = True

    def migrate_item_sound_links(self, items: ItemService) -> None:
        """Persist linked resources before replacing legacy item assignments."""
        if self._storage_unreadable:
            return
        current = items.dump_state()
        if isinstance(current, dict):
            return
        legacy = items.legacy_elevators
        normalized, catalog = normalize_item_sound_links(
            current + legacy, self.dump_state()
        )
        if normalized == current + legacy:
            return
        # A failure leaves the old URLs playable. A restart repeats this operation
        # against stable resource IDs if only the catalog write completed.
        try:
            self._commit(
                {entry["id"]: SoundResource.model_validate(entry) for entry in catalog}
            )
        except (OSError, SoundSourceError):
            LOGGER.exception(
                "Could not register legacy item sounds; keeping their URLs."
            )
            return
        items.restore_state(normalized[: len(current)])
        items.legacy_elevators = normalized[len(current) :]
        # Elevator adoption saves both stores; saving here would drop them first.
        if not items.legacy_elevators:
            items.save_state()

    def dump_state(self) -> list[dict]:
        """Return authored source data for saves and checkpoints."""
        return [
            entry.model_dump(exclude_none=True) for entry in self.resources.values()
        ]

    def restore_state(self, raw: object) -> None:
        """Restore catalog metadata without requiring historical audio bytes."""
        if not isinstance(raw, list):
            raise SoundSourceError("Sound library state must be a list.")
        loaded: dict[str, SoundResource] = {}
        for value in raw:
            resource = SoundResource.model_validate(value)
            if (
                resource.id in loaded
                or resource.id in self.builtins
                or resource.source == "builtin"
            ):
                raise SoundSourceError("Sound resource IDs must be unique.")
            if resource.source == "link":
                if not resource.url:
                    raise SoundSourceError("A linked sound needs a public URL.")
                public_sound_url(resource.url)
            if (
                resource.source == "upload"
                and resource.kind == "recording"
                and not resource.blob
            ):
                raise SoundSourceError("An uploaded recording needs a file.")
            for entry in resource.entries or []:
                public_sound_url(entry.url)
            loaded[resource.id] = resource
        self._validate_size(loaded)
        self.resources = loaded

    def find(self, identifier: str) -> SoundResource | None:
        """Return the current resource entry for an ID."""
        return self.resources.get(identifier) or self.builtins.get(identifier)

    def display_name(self, reference: object) -> str | None:
        """A `sound:` reference's library name, or Missing sound; None for anything else."""
        if not isinstance(reference, str) or not reference.startswith("sound:"):
            return None
        resource = self.find(reference[6:])
        return resource.name if resource else "Missing sound"

    def resolve(self, reference: str) -> str:
        """Resolve recordings and streams and leave existing sound URLs intact."""
        if not reference.startswith("sound:"):
            return reference
        resource = self.find(reference[6:])
        return self.playable_url(resource) if resource else ""

    def gain(self, reference: str, volume: int = 100) -> float | None:
        """Return the playback gain for a library sound at a percent volume.

        None means full volume, so packets leave the field out.
        """
        resource = self.find(reference[6:]) if reference.startswith("sound:") else None
        own = resource.volume if resource and resource.volume is not None else 100
        percent = own * volume
        return None if percent == 10000 else percent / 10000

    def playable_url(self, resource: SoundResource) -> str:
        """Return a playback URL if the required source is present."""
        if resource.blob:
            return (
                f"{self.url_prefix}{resource.blob}"
                if self.blob_exists(resource)
                else ""
            )
        return "" if resource.kind == "playlist" else resource.url or ""

    def validate_reference(self, reference: str, *, continuous: bool) -> None:
        """Recheck picker choices at the time a builder applies the assignment."""
        if not reference.startswith("sound:"):
            return
        sound = self.find(reference[6:])
        if sound is None or sound.blob and not self.blob_exists(sound):
            raise SoundSourceError("That sound is no longer available.")
        if not continuous and sound.kind != "recording":
            raise SoundSourceError("Choose a recording for this sound.")

    def validate_ambiance(self, reference: str, what: str = "ambiance") -> None:
        """Allow a recording or live stream as a looping source such as an ambiance."""
        self.validate_reference(reference, continuous=True)
        sound = self.find(reference.removeprefix("sound:"))
        if sound is not None and sound.kind == "playlist":
            raise SoundSourceError(
                f"Choose a recording or live stream for this {what}."
            )

    def blob_exists(self, resource: SoundResource) -> bool:
        """Check whether this grid still has the exact uploaded recording."""
        return bool(
            self.blob_dir
            and resource.blob
            and (self.blob_dir / resource.blob).is_file()
        )

    def blob_asset(self, identifier: str) -> tuple[Path, str] | None:
        """Find a currently published upload by its immutable content hash."""
        if self.blob_dir is None or not re.fullmatch(r"[0-9a-f]{64}", identifier):
            return None
        resource = next(
            (sound for sound in self.resources.values() if sound.blob == identifier),
            None,
        )
        if resource is None or not resource.mime or not self.blob_exists(resource):
            return None
        return self.blob_dir / identifier, resource.mime

    def catalog(
        self,
        purpose: str = "manage",
        capabilities: tuple[bool, bool] | None = None,
    ) -> list[dict]:
        """Project ordered picker rows with current playback and management affordances."""
        resources = [*self.builtins.values(), *self.resources.values()]
        rows = []
        for entry in sorted(
            resources,
            key=lambda sound: (
                sound.source != "builtin",
                sound.name.casefold(),
                sound.id,
            ),
        ):
            if purpose == "one-shot" and entry.kind != "recording":
                continue
            if purpose == "ambiance" and entry.kind == "playlist":
                continue
            if purpose != "manage" and entry.blob and not self.blob_exists(entry):
                continue
            row = entry.model_dump(exclude={"blob", "url", "mime"}, exclude_none=True)
            if url := self.playable_url(entry):
                row["url"] = url
            if entry.blob and not self.blob_exists(entry):
                row["warning"] = "The uploaded recording is missing."
            if capabilities is not None:
                editable = self._can_modify(entry, capabilities)
                row.update(canEdit=editable, canRemove=editable)
                if editable and entry.source == "link":
                    row["sourceUrl"] = entry.url
            rows.append(row)
        return rows

    async def handle(
        self,
        request: SoundLibraryRequest,
        *,
        owner: str,
        capabilities: Callable[[], tuple[bool, bool]],
        usages: Callable[[str], list[str]],
        rate_allowed: Callable[[], bool],
    ) -> tuple[SoundLibraryResult, bool]:
        """Apply a management intent and report whether to publish an update."""
        result = SoundLibraryResult(requestId=request.requestId)
        action = request.action
        self._expire_uploads()
        try:
            if action == "list":
                can_link, can_upload = capabilities()
                result.sounds = self.catalog(request.purpose, (can_link, can_upload))
                if request.purpose == "manage":
                    for row in result.sounds:
                        row["useCount"] = len(usages(row["id"]))
                result.canAddLink = can_link
                result.canUpload = (
                    can_upload and self.blob_dir is not None and self.chunk_bytes > 0
                )
                result.maxUploadBytes = self.max_upload_bytes
                result.fields = [
                    {
                        "id": "name",
                        "label": "Name",
                        "tooltip": "Name this sound in the shared library.",
                        "valueType": "text",
                        "minLength": 1,
                        "maxLength": MAX_SOUND_NAME_LENGTH,
                    },
                    {
                        "id": "volume",
                        "label": "Volume",
                        "tooltip": "How loud this sound plays everywhere it is used, as a percent.",
                        "valueType": "number",
                        "range": {"min": 0, "max": 100, "step": 1},
                    },
                    {
                        "id": "url",
                        "label": "Public audio URL",
                        "tooltip": "Use a public audio recording, stream or playlist URL.",
                        "valueType": "text",
                        "minLength": 1,
                        "maxLength": MAX_URL_LENGTH,
                    },
                ]
                return result, False
            if action == "cancel_upload":
                self._abort_upload(request.uploadId, owner)
                return result, False
            if action not in {"upload_chunk", "finish_upload"} and not rate_allowed():
                raise SoundSourceError(
                    "Wait before making another sound library change."
                )
            if action in {"begin_upload", "upload_chunk", "finish_upload"}:
                self._require(capabilities()[1])
                return self._handle_upload(owner, request, result)
            resource = self.find(request.soundId or "")
            if action == "add_link":
                self._require(capabilities()[0])
                replacement = await self._linked_resource(request, None)
                self._require(capabilities()[0])
                self._save(replacement)
                result.soundId = replacement.id
                result.message = replacement.warning or "Sound added."
                return result, True
            if resource is None:
                raise SoundSourceError("That sound is no longer available.")
            self._require(self._can_modify(resource, capabilities()))
            if action == "replace_link":
                self._require(resource.source == "link")
                replacement = await self._linked_resource(request, resource)
                self._require(capabilities()[0])
                if self.find(resource.id) != resource:
                    raise SoundSourceError("Sound changed. Review and retry.")
                if replacement.kind != resource.kind and usages(resource.id):
                    raise SoundSourceError(
                        "Choose the same source type while this sound is in use."
                    )
                self._save(replacement)
                result.message = replacement.warning or "Sound replaced."
            elif action == "test":
                replacement = await self._test(resource, keep_invalid=True)
                self._require(self._can_modify(resource, capabilities()))
                if self.find(resource.id) != resource:
                    raise SoundSourceError("Sound changed. Review and retry.")
                result.message = replacement.warning or "Sound source is available."
                result.ok = replacement.warning is None
                if replacement == resource:
                    return result, False
                self._save(replacement)
            elif action == "rename":
                self._save(
                    resource.model_copy(update={"name": self._name(request.name)})
                )
                result.message = "Sound renamed."
            elif action == "set_volume":
                volume = request.volume
                if volume is None or not 0 <= volume <= 100:
                    raise SoundSourceError("Volume must be 0 to 100 percent.")
                self._save(
                    resource.model_copy(
                        update={"volume": None if volume == 100 else volume}
                    )
                )
                result.message = f"Volume set to {volume} percent."
            elif action == "remove":
                used_by = usages(resource.id)
                if used_by:
                    raise SoundSourceError(
                        f"This sound is used by {len(used_by)} sound fields. Assign a replacement before removing it."
                    )
                self._remove(resource)
                result.message = "Sound removed."
            result.soundId = resource.id
            return result, True
        except (SoundSourceError, OSError) as exc:
            if action in {"upload_chunk", "finish_upload"}:
                self._abort_upload(request.uploadId, owner)
            result.ok = False
            result.message = (
                str(exc)
                if isinstance(exc, SoundSourceError)
                else "The grid could not save the sound. Try again."
            )
            return result, False

    @staticmethod
    def _name(value: str | None) -> str:
        value = (value or "").strip()
        if not value:
            raise SoundSourceError("Enter a name for the sound.")
        return value

    @staticmethod
    def _require(allowed: bool) -> None:
        if not allowed:
            raise SoundSourceError("You do not have permission to change this sound.")

    @staticmethod
    def _can_modify(resource: SoundResource, capabilities: tuple[bool, bool]) -> bool:
        can_link, can_upload = capabilities
        return (resource.source == "link" and can_link) or (
            resource.source == "upload" and can_upload
        )

    def can_modify(self, identifier: str, permissions: tuple[bool, bool]) -> bool:
        """Apply the source-specific permission rule to a resource ID."""
        resource = self.find(identifier)
        return resource is not None and self._can_modify(resource, permissions)

    async def _linked_resource(
        self, request: SoundLibraryRequest, previous: SoundResource | None
    ) -> SoundResource:
        name = self._name(
            request.name
            if request.name is not None
            else previous.name
            if previous
            else None
        )
        url = public_sound_url(request.url or "")
        kind = request.kind or (previous.kind if previous else "recording")
        candidate = SoundResource(
            id=previous.id if previous else uuid4().hex,
            name=name,
            source="link",
            kind=kind,
            url=url,
        )
        return await self._test(candidate, allow_unavailable=kind == "stream")

    async def _test(
        self,
        resource: SoundResource,
        *,
        allow_unavailable: bool = True,
        keep_invalid: bool = False,
    ) -> SoundResource:
        if resource.blob:
            return resource.model_copy(
                update={
                    "warning": None
                    if self.blob_exists(resource)
                    else "The uploaded recording is missing."
                }
            )
        if not resource.url:
            return resource
        if self._probes >= 3:
            raise SoundSourceError(
                "The grid is already testing several links. Try again shortly."
            )
        self._probes += 1
        task = asyncio.create_task(
            asyncio.to_thread(probe_sound, resource.url, resource.kind)
        )

        def release(completed: asyncio.Task) -> None:
            self._probes -= 1
            if not completed.cancelled():
                completed.exception()

        task.add_done_callback(release)
        try:
            _, entries = await asyncio.wait_for(asyncio.shield(task), timeout=10)
        except TimeoutError as exc:
            message = "The audio host took too long to respond."
            if not allow_unavailable:
                raise SoundSourceUnavailable(message) from exc
            return resource.model_copy(update={"warning": message})
        except SoundSourceUnavailable as exc:
            if not allow_unavailable:
                raise
            return resource.model_copy(update={"warning": str(exc)})
        except SoundSourceError as exc:
            if not keep_invalid:
                raise
            return resource.model_copy(update={"warning": str(exc)})
        return resource.model_copy(update={"warning": None, "entries": entries or None})

    def _handle_upload(
        self, owner: str, request: SoundLibraryRequest, result: SoundLibraryResult
    ) -> tuple[SoundLibraryResult, bool]:
        if self.blob_dir is None or self.chunk_bytes <= 0:
            raise SoundSourceError("Sound uploads are disabled on this grid.")
        if request.action == "begin_upload":
            if len(self._uploads) >= 8 or any(
                upload.owner == owner for upload in self._uploads.values()
            ):
                raise SoundSourceError("Finish or cancel a pending sound upload first.")
            previous = self.find(request.soundId) if request.soundId else None
            if request.soundId and (previous is None or previous.source != "upload"):
                raise SoundSourceError("Choose an uploaded sound to replace.")
            name = self._name(
                request.name
                if request.name is not None
                else previous.name
                if previous
                else None
            )
            filename = PurePath(request.filename or "").name
            self.blob_dir.mkdir(parents=True, exist_ok=True)
            upload_id = uuid4().hex
            path = self.blob_dir / f".upload-{upload_id}"
            path.touch(exist_ok=False)
            self._uploads[upload_id] = _Upload(
                owner, filename, name, path, previous, time.monotonic()
            )
            result.uploadId = upload_id
            result.chunkBytes = self.chunk_bytes
            return result, False
        upload = self._uploads.get(request.uploadId or "")
        if upload is None or upload.owner != owner:
            raise SoundSourceError("The upload expired. Start the upload again.")
        upload.updated = time.monotonic()
        if request.action == "upload_chunk":
            try:
                chunk = base64.b64decode(request.data or "", validate=True)
            except (binascii.Error, ValueError) as exc:
                raise SoundSourceError(
                    "An upload chunk was invalid. Start the upload again."
                ) from exc
            if not chunk or len(chunk) > self.chunk_bytes:
                raise SoundSourceError("An upload chunk exceeded the allowed size.")
            if upload.size + len(chunk) > self.max_upload_bytes:
                raise SoundSourceError(
                    f"The maximum upload size is {self.max_upload_bytes / 1_000_000:g} MB."
                )
            with upload.path.open("ab") as stream:
                stream.write(chunk)
            upload.size += len(chunk)
            return result, False
        if (
            upload.previous is not None
            and self.find(upload.previous.id) != upload.previous
        ):
            raise SoundSourceError("Sound changed. Review and retry.")
        identifier = upload.previous.id if upload.previous else uuid4().hex
        if upload.filename.lower().endswith((".m3u", ".m3u8", ".pls")):
            with upload.path.open("rb") as stream:
                entries = playlist_entries(stream.read(MAX_PLAYLIST_BYTES + 1))
            resource = SoundResource(
                id=identifier,
                name=upload.name,
                source="upload",
                kind="playlist",
                entries=entries,
            )
        else:
            mime, duration = inspect_upload(upload.path)
            with upload.path.open("r+b") as stream:
                digest = sha256()
                for chunk in iter(lambda: stream.read(65_536), b""):
                    digest.update(chunk)
                os.fsync(stream.fileno())
            blob = digest.hexdigest()
            resource = SoundResource(
                id=identifier,
                name=upload.name,
                source="upload",
                kind="recording",
                blob=blob,
                mime=mime,
                duration=duration,
            )
        if upload.previous and resource.kind != upload.previous.kind:
            raise SoundSourceError("Replace the sound with the same source type.")
        destination = self.blob_dir / resource.blob if resource.blob else None
        created = destination is not None and not destination.exists()
        if created and destination is not None:
            upload.path.replace(destination)
        try:
            self._save(resource)
        except (SoundSourceError, OSError):
            if created and destination is not None:
                destination.unlink(missing_ok=True)
            raise
        if upload.previous and upload.previous.blob != resource.blob:
            self._purge_blob(upload.previous)
        self._abort_upload(request.uploadId, owner)
        result.soundId = resource.id
        result.message = "Sound uploaded."
        return result, True

    def abort_uploads(self, owner: str) -> None:
        """Discard staged bytes when their websocket closes."""
        for key, upload in tuple(self._uploads.items()):
            if upload.owner == owner:
                self._abort_upload(key, owner)

    def _expire_uploads(self) -> None:
        for key, upload in tuple(self._uploads.items()):
            if time.monotonic() - upload.updated > UPLOAD_TIMEOUT:
                self._abort_upload(key, upload.owner)

    def _abort_upload(self, identifier: str | None, owner: str) -> None:
        if identifier is None:
            return
        upload = self._uploads.get(identifier)
        if upload is not None and upload.owner == owner:
            upload.path.unlink(missing_ok=True)
            del self._uploads[identifier]

    @staticmethod
    def _validate_size(resources: dict[str, SoundResource]) -> None:
        if (
            len(resources) > 500
            or sum(len(sound.model_dump_json()) for sound in resources.values())
            > MAX_CATALOG_BYTES
        ):
            raise SoundSourceError("The sound library is full.")

    def _commit(self, resources: dict[str, SoundResource]) -> None:
        if self._storage_unreadable:
            raise SoundSourceError("Sound library storage is unavailable.")
        self._validate_size(resources)
        if self.state_file is not None:
            write_json_atomic(
                self.state_file,
                [entry.model_dump(exclude_none=True) for entry in resources.values()],
            )
        self.resources = resources

    def _save(self, resource: SoundResource) -> None:
        self._commit({**self.resources, resource.id: resource})

    def _remove(self, resource: SoundResource) -> None:
        self._commit(
            {key: entry for key, entry in self.resources.items() if key != resource.id}
        )
        self._purge_blob(resource)

    def _purge_blob(self, resource: SoundResource) -> None:
        if (
            self.blob_dir
            and resource.blob
            and not any(
                sound.blob == resource.blob for sound in self.resources.values()
            )
        ):
            try:
                (self.blob_dir / resource.blob).unlink(missing_ok=True)
            except OSError:
                LOGGER.warning(
                    "Could not clean up replaced recording %s",
                    resource.blob,
                    exc_info=True,
                )
