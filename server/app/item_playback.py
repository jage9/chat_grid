"""Project item sound sources and control shared playlists on the grid."""

from __future__ import annotations

import itertools
import random
from dataclasses import dataclass, field
from typing import Literal

from .protocol_models.audio import ItemSoundPlayback
from .protocol_models.items import WorldItem
from .sound_library import SoundLibrary
from .sound_sources import PlaylistEntry

RepeatMode = Literal["off", "one", "all"]


@dataclass
class EmitterTimeline:
    """One enabled ordinary emitter's grid-owned recording playhead."""

    source: str
    url: str
    started_at: int
    sequence: int
    active: bool


def emit_reference(item: WorldItem) -> str:
    """Return the item's one emitted sound reference."""

    return str(item.params.get("emitSound", item.emitSound) or "").strip()


@dataclass
class Playlist:
    """One item's independent order, playhead and operator settings."""

    resource_id: str
    entries: list[PlaylistEntry]
    order: list[int]
    started_at: int
    sequence: int
    action_revision: int
    cursor: int = 0
    repeat: RepeatMode = "off"
    mode: Literal["sequential", "random", "shuffle"] = "sequential"
    finished: bool = False
    active: bool = True
    verified_durations: dict[int, float] = field(default_factory=dict)

    @property
    def index(self) -> int:
        """Return the catalog index in the current playback order."""

        return self.order[self.cursor]


class ItemPlayback:
    """Resolve sources and own the current selection even without subscribers."""

    def __init__(self, library: SoundLibrary) -> None:
        self.library = library
        self._states: dict[str, Playlist] = {}
        self._emitter_timelines: dict[str, EmitterTimeline] = {}
        self._sequences = itertools.count(1)

    def remove(self, item_id: str) -> None:
        """Forget runtime state for a removed item."""

        self._states.pop(item_id, None)
        self._emitter_timelines.pop(item_id, None)

    def clear(self) -> None:
        """Discard runtime playheads after a world restore."""

        self._states.clear()
        self._emitter_timelines.clear()

    def random_mode(self, item_id: str) -> bool:
        """Return whether one item's radio playlist chooses entries randomly."""

        state = self._states.get(item_id)
        return state is not None and state.mode == "random"

    def emitter_source(
        self,
        item: WorldItem,
        now: int,
        selected: ItemSoundPlayback | None,
    ) -> ItemSoundPlayback | None:
        """Project a shared clock for ordinary seekable recording emitters.

        Playlists retain their own selection clock, and radio stations keep their
        existing source projection. Stream URLs are not assigned a synchronized
        recording timeline.
        """

        return self.recording_source(
            item.id,
            emit_reference(item),
            now,
            selected,
            enabled=item.params.get("enabled") is not False,
        )

    def recording_source(
        self,
        key: str,
        reference: str,
        now: int,
        selected: ItemSoundPlayback | None,
        *,
        enabled: bool = True,
    ) -> ItemSoundPlayback | None:
        """Maintain the same recording clock for item and elevator emitters."""
        if selected is not None and selected.kind != "recording":
            self._emitter_timelines.pop(key, None)
            return selected

        url = selected.url if selected is not None else self.library.resolve(reference)
        if not reference or not url:
            self._emitter_timelines.pop(key, None)
            return selected

        state = self._emitter_timelines.get(key)
        if state is None or state.source != reference or state.url != url:
            state = EmitterTimeline(
                source=reference,
                url=url,
                started_at=now,
                sequence=next(self._sequences),
                active=enabled,
            )
            self._emitter_timelines[key] = state
        elif state.active != enabled:
            state.active = enabled
            state.started_at = now
            state.sequence = next(self._sequences)

        result = (
            selected.model_copy()
            if selected is not None
            else ItemSoundPlayback(kind="recording", url=url)
        )
        result.kind = "recording"
        result.url = url
        result.entryKind = "recording"
        result.sequence = state.sequence
        result.elapsedMs = max(0, now - state.started_at)
        if not enabled:
            result.url = None
        return result

    def source(self, item: WorldItem, now: int) -> ItemSoundPlayback | None:
        """Return the resolved source and authoritative elapsed time."""

        reference = emit_reference(item)
        resource = (
            self.library.find(reference.removeprefix("sound:"))
            if reference.startswith("sound:")
            else None
        )
        entries = (
            self.library.playlist_entries(resource)
            if resource and resource.kind == "playlist"
            else []
        )
        if resource is None or not entries:
            self._states.pop(item.id, None)
            if resource is not None and resource.kind != "playlist":
                return ItemSoundPlayback(
                    kind=resource.kind,
                    url=self.library.playable_url(resource),
                    entryName=resource.name,
                    duration=resource.duration,
                    gain=self.library.gain(reference),
                )
            if reference.startswith("sound:"):
                return ItemSoundPlayback(kind="recording")
            return None

        return self.playlist_source(
            item.id,
            resource.id,
            entries,
            now,
            enabled=item.params.get("enabled") is not False,
            repeat="off" if item.type == "radio_station" else "all",
        )

    def playlist_source(
        self,
        key: str,
        resource_id: str,
        entries: list[PlaylistEntry],
        now: int,
        *,
        enabled: bool = True,
        repeat: RepeatMode = "all",
    ) -> ItemSoundPlayback:
        """Project an independent ordered selection for an item or world sound field."""
        state = self._states.get(key)
        if (
            state is None
            or state.resource_id != resource_id
            or state.entries != entries
        ):
            state = Playlist(
                resource_id=resource_id,
                entries=entries,
                order=list(range(len(entries))),
                repeat=repeat,
                started_at=now,
                sequence=next(self._sequences),
                action_revision=next(self._sequences),
                active=enabled,
            )
            self._states[key] = state
        elif state.active != enabled:
            state.active = enabled
            self._restart(state, now)
        entry = entries[state.index]
        gain = self.library.gain(f"sound:{resource_id}")
        if entry.gain is not None:
            gain = (1 if gain is None else gain) * entry.gain
        return ItemSoundPlayback(
            kind="playlist",
            url=entry.url if enabled and not state.finished else None,
            entryKind=entry.kind,
            entryName=entry.title,
            sequence=state.sequence,
            actionRevision=state.action_revision,
            elapsedMs=max(0, now - state.started_at),
            duration=state.verified_durations.get(state.index, entry.duration),
            repeat=state.repeat,
            shuffle=state.mode == "shuffle",
            gain=gain,
        )

    def operate(
        self, item: WorldItem, action: str, expected_revision: int, now: int
    ) -> str:
        """Apply one shared radio action to the same selection the actor saw."""

        if item.type != "radio_station":
            raise ValueError("Playlist controls are only available for radio stations.")
        source = self.source(item, now)
        state = self._states.get(item.id)
        if (
            state is None
            or source is None
            or expected_revision != state.action_revision
        ):
            raise ValueError("Playlist changed. Reopen item actions.")
        if action == "repeat":
            next_modes: dict[RepeatMode, RepeatMode] = {
                "off": "one",
                "one": "all",
                "all": "off",
            }
            state.repeat = next_modes[state.repeat]
            state.action_revision = next(self._sequences)
            return f"Repeat {state.repeat}."
        if action in ("shuffle", "random"):
            enabled = state.mode != action
            if state.mode == "random":
                state.cursor = state.index
                state.order = list(range(len(state.entries)))
            if action == "random" and enabled:
                self._random_round(state, keep_current=True)
            else:
                # Preserve the entries already heard when toggling Shuffle.
                remaining = state.order[state.cursor + 1 :]
                if enabled:
                    random.shuffle(remaining)
                else:
                    remaining.sort()
                state.order[state.cursor + 1 :] = remaining
            state.mode = (
                "sequential"
                if not enabled
                else ("random" if action == "random" else "shuffle")
            )
            state.action_revision = next(self._sequences)
            return f"{action.capitalize()} {'on' if enabled else 'off'}."
        if action not in ("next", "previous"):
            raise ValueError("Unknown playlist operation.")
        if (
            state.mode == "random"
            and action == "next"
            and state.cursor == len(state.order) - 1
        ):
            self._random_round(state)
        else:
            state.cursor = (state.cursor + (1 if action == "next" else -1)) % len(
                state.order
            )
        self._restart(state, now)
        return f"Selected {state.entries[state.index].title}."

    def advance_if_due(self, item: WorldItem, now: int) -> bool:
        """Advance an authored finite track when its server clock expires."""

        self.source(item, now)
        state = self._states.get(item.id)
        return state is not None and self.advance_playlist(state, now)

    def advance_playlist(self, state: Playlist, now: int) -> bool:
        """Advance an active finite selection at the end of the recording."""
        entry = state.entries[state.index]
        duration = state.verified_durations.get(state.index, entry.duration)
        if (
            not state.active
            or state.finished
            or entry.kind != "recording"
            or not duration
            or now - state.started_at < duration * 1000
        ):
            return False
        self._advance(state, now)
        return True

    def verify_duration(
        self, item: WorldItem, sequence: int, duration: float, now: int
    ) -> bool:
        """Use a duration read by the grid while the same recording stays selected."""

        source = self.source(item, now)
        if (
            source is None
            or source.kind != "playlist"
            or not source.url
            or source.entryKind != "recording"
            or source.sequence != sequence
        ):
            return False
        state = self._states[item.id]
        state.verified_durations[state.index] = duration
        return True

    def report_failure(self, item: WorldItem, sequence: int, now: int) -> bool:
        """Try another entry when the grid's own probe confirms a source failure."""

        source = self.source(item, now)
        if source is None or not source.url or source.sequence != sequence:
            return False
        self._advance(self._states[item.id], now, failed=True)
        return True

    def _restart(self, state: Playlist, now: int) -> None:
        state.started_at = now
        state.sequence = next(self._sequences)
        state.action_revision = next(self._sequences)
        state.finished = False

    def _advance(self, state: Playlist, now: int, *, failed: bool = False) -> None:
        self._restart(state, now)
        if state.repeat == "one" and not failed:
            return
        if state.cursor < len(state.order) - 1:
            state.cursor += 1
        elif state.repeat == "all" and not failed:
            if state.mode == "random":
                self._random_round(state)
            else:
                state.cursor = 0
        else:
            state.finished = True

    @staticmethod
    def _random_round(state: Playlist, *, keep_current: bool = False) -> None:
        """Use the existing order and cursor so Previous can revisit a random pick."""
        indices = range(len(state.entries))
        order = [state.index] if keep_current else []
        while len(order) < len(indices):
            order.append(random.choice(indices))  # nosec B311
        state.order = order
        state.cursor = 0
