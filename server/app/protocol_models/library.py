"""Sound-library request and response envelopes, separate from storage and probing."""

from typing import Literal
from pydantic import Field
from .common import BasePacket, BuilderField, PublicSound
from .context_actions import (
    ContextActionDescriptor,
    ClientActionExecutor,
    InteractionAction,
)
from .items import ItemInteractionView
from ..sound_sources import MAX_URL_LENGTH, SoundKind

MAX_SOUND_NAME_LENGTH = 120
MAX_CHUNK_BYTES = 192 * 1024


class SoundLibraryRequest(BasePacket):
    """Ask for an applicable picker or apply a resource management action."""

    type: Literal["sound_library"]
    requestId: str = Field(min_length=1, max_length=100)
    action: Literal[
        "list",
        "context",
        "add_link",
        "rename",
        "set_volume",
        "replace_link",
        "replace_all",
        "remove",
        "test",
        "begin_upload",
        "upload_chunk",
        "finish_upload",
        "cancel_upload",
    ]
    purpose: Literal["one-shot", "continuous", "ambiance", "manage"] = "manage"
    soundId: str | None = Field(default=None, max_length=96)
    replacementId: str | None = Field(default=None, max_length=96)
    name: str | None = Field(default=None, max_length=MAX_SOUND_NAME_LENGTH)
    url: str | None = Field(default=None, max_length=MAX_URL_LENGTH)
    volume: int | None = None
    kind: SoundKind | None = None
    filename: str | None = Field(default=None, max_length=255)
    uploadId: str | None = Field(default=None, max_length=64)
    data: str | None = Field(default=None, max_length=MAX_CHUNK_BYTES * 4 // 3)
    interaction: InteractionAction | None = None
    value: str | None = Field(default=None, max_length=10000)


class SoundLibraryAction(ContextActionDescriptor):
    """A context action grouped into the local Sound or Link picker list."""

    source: Literal["sound", "link"] | None = None


class SoundLibraryResult(BasePacket):
    """Report a library action and any current, permitted picker choices."""

    type: Literal["sound_library_result"] = "sound_library_result"
    requestId: str
    ok: bool = True
    message: str = ""
    sounds: list[PublicSound] | None = None
    canAddLink: bool | None = None
    canUpload: bool | None = None
    maxUploadBytes: int | None = None
    fields: list[BuilderField] | None = None
    soundId: str | None = None
    uploadId: str | None = None
    chunkBytes: int | None = None
    actions: list[SoundLibraryAction] | None = None
    resourceActions: dict[str, list[SoundLibraryAction]] | None = None
    view: ItemInteractionView | None = None
    next: ClientActionExecutor | None = None
    submit: InteractionAction | None = None


class SoundLibraryUpdate(BasePacket):
    """Replace the playback catalog from one canonical server snapshot."""

    type: Literal["sound_library_update"] = "sound_library_update"
    sounds: list[PublicSound]
