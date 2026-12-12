"""One private, revision-checked playlist editor per sound library user."""

from __future__ import annotations

from dataclasses import dataclass, field
from secrets import token_hex
from typing import TYPE_CHECKING

from . import ordered_list
from .protocol_models.context_actions import InteractionAction
from .protocol_models.items import (
    ItemInteractionRow,
    ItemInteractionSound,
    ItemInteractionView,
)
from .protocol_models.library import (
    MAX_SOUND_NAME_LENGTH,
    SoundLibraryRequest,
    SoundLibraryResult,
)
from .sound_library import SoundLibrary, SoundResource
from .sound_sources import MAX_PLAYLIST_ENTRIES, SoundSourceError

if TYPE_CHECKING:
    from .client import ClientConnection


@dataclass
class PlaylistDraft:
    """Keep unsaved order on the grid and accept only actions from the current view."""

    original: SoundResource | None
    name: str = ""
    members: list[str] = field(default_factory=list)
    offers: dict[str, tuple[str, str]] = field(default_factory=dict)

    def offer(self, operation: str, target: str = "") -> InteractionAction:
        """Bind one opaque action to this view and connection."""
        token = token_hex(12)
        self.offers[token] = (operation, target)
        return InteractionAction(id="playlist", data={"token": token})

    def view(
        self, library: SoundLibrary, operation: str, target: str, value: str | None
    ) -> ItemInteractionView:
        """Apply a draft edit and return its next list, entry actions or name prompt."""
        if operation == "new":
            return ItemInteractionView(
                id="name",
                kind="text",
                title="Playlist name",
                label="Playlist name",
                maxLength=MAX_SOUND_NAME_LENGTH,
                submit=self.offer("name"),
            )
        if operation == "name":
            self.name = (value or "").strip()
            if not 1 <= len(self.name) <= MAX_SOUND_NAME_LENGTH:
                raise SoundSourceError(
                    f"Enter a playlist name of up to {MAX_SOUND_NAME_LENGTH} characters."
                )
        rows: list[ItemInteractionRow] = []

        def row(
            key: str,
            label: str,
            help_text: str,
            op: str,
            arg: str = "",
            preview: str = "",
        ) -> None:
            rows.append(
                ItemInteractionRow(
                    id=key,
                    label=label,
                    tooltip=help_text,
                    action=self.offer(op, arg),
                    sound=ItemInteractionSound(value=f"sound:{preview}")
                    if preview
                    else None,
                )
            )

        def label_for(identifier: str) -> str:
            sound = library.find(identifier)
            return sound.name if sound else "Missing sound"

        focus = target
        if operation == "add":
            for sound in library.catalog("ambiance"):
                row(
                    sound["id"],
                    sound["name"],
                    "Add this sound to the end of the playlist.",
                    "append",
                    sound["id"],
                    sound["id"],
                )
            return ItemInteractionView(
                id="playlist-add",
                kind="list",
                title="Add sound",
                rows=rows,
                back=self.offer("list", "add"),
            )
        if operation == "append":
            if len(self.members) >= MAX_PLAYLIST_ENTRIES:
                raise SoundSourceError("This playlist is full.")
            library.validate_ambiance(f"sound:{target}", "playlist entry")
            self.members.append(target)
            focus = f"entry:{len(self.members) - 1}"
        if operation in {"entry", "up", "down", "remove"}:
            index = ordered_list.entry_index(
                target, len(self.members), "This entry has changed."
            )
            if operation == "entry":
                for key, label, tooltip in ordered_list.move_controls(
                    index,
                    len(self.members),
                    "Play this entry earlier.",
                    "Play this entry later.",
                ):
                    row(key, label, tooltip, key, target)
                row(
                    "remove",
                    "Remove entry",
                    "Remove this occurrence from the playlist.",
                    "remove",
                    target,
                )
                return ItemInteractionView(
                    id="playlist-entry",
                    kind="list",
                    title=label_for(self.members[index]),
                    rows=rows,
                    back=self.offer("list", f"entry:{index}"),
                )
            if operation == "remove":
                self.members.pop(index)
                index = min(index, len(self.members) - 1)
            else:
                index = ordered_list.move(self.members, index, operation)
            focus = f"entry:{index}" if index >= 0 else "add"
        for i, member in enumerate(self.members):
            row(
                f"entry:{i}",
                f"{i + 1}. {label_for(member)}",
                "Move or remove this entry.",
                "entry",
                str(i),
                member,
            )
        if len(self.members) < MAX_PLAYLIST_ENTRIES:
            row("add", "Add sound", "Choose an existing recording or stream.", "add")
        if self.members:
            row(
                "save",
                "Save playlist",
                "Publish this playlist for everyone on the grid.",
                "save",
            )
        return ItemInteractionView(
            id="playlist", kind="list", title=self.name, rows=rows, focus=focus
        )


def edit_playlist(
    library: SoundLibrary,
    client: ClientConnection,
    packet: SoundLibraryRequest,
    *,
    opening: bool = False,
    original: SoundResource | None = None,
) -> SoundLibraryResult:
    """Open or continue a playlist from a checked library action."""
    draft: PlaylistDraft | None
    if opening:
        draft = PlaylistDraft(original)
        if original:
            if original.source != "playlist":
                raise SoundSourceError("Choose a library playlist.")
            draft.name = original.name
            draft.members = list(original.members or [])
        client.playlist_draft = draft
        op, target = ("list" if original else "new"), ""
    else:
        draft = client.playlist_draft
        token = packet.interaction.data.get("token", "") if packet.interaction else ""
        if not draft or token not in draft.offers:
            raise SoundSourceError(
                "This playlist action has expired. Open the playlist again."
            )
        op, target = draft.offers[token]
    if draft.original and library.find(draft.original.id) != draft.original:
        raise SoundSourceError("Playlist changed. Reopen it and try again.")
    result = SoundLibraryResult(requestId=packet.requestId)
    if op == "save":
        result.soundId = library.save_playlist(
            draft.original, draft.name, draft.members
        )
        result.message = "Playlist saved."
        client.playlist_draft = None
    else:
        previous = draft.offers
        draft.offers = {}
        try:
            result.view = draft.view(library, op, target, packet.value)
        except SoundSourceError:
            draft.offers = previous
            raise
    return result
