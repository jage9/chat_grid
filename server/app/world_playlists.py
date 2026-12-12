"""Project independent ambiance and elevator playlists on the grid's playback clock."""

from __future__ import annotations

import asyncio
from typing import TYPE_CHECKING

from . import sound_sources

from .builder_list import with_list_entry
from .item_playback import ItemPlayback
from .protocol_models.audio import ItemSoundPlayback
from .protocol_models.builder import (
    AmbianceRemovePacket,
    AmbianceUpsertPacket,
    ElevatorRemovePacket,
    ElevatorUpsertPacket,
)
from .protocol_models.spaces import AmbianceRegion, Elevator

if TYPE_CHECKING:
    from .server import SignalingServer


class WorldPlaylists(ItemPlayback):
    """Keep playheads out of authored structures and publish only track changes."""

    def __init__(self, server: SignalingServer) -> None:
        super().__init__(server.sound_library)
        self.server = server
        self._measuring: set[str] = set()
        self._unmeasured: set[str] = set()

    def _selection(self, key: str, reference: str) -> ItemSoundPlayback | None:
        resource = (
            self.library.find(reference[6:]) if reference.startswith("sound:") else None
        )
        if resource and resource.kind == "playlist":
            entries = self.library.playlist_entries(resource)
            if entries:
                self._emitter_timelines.pop(key, None)
                return self.playlist_source(
                    key, resource.id, entries, self.server.item_service.now_ms()
                )
        elif (
            resource
            and resource.kind == "recording"
            and not key.startswith("ambiance:")
        ):
            self._states.pop(key, None)
            selection = ItemSoundPlayback(
                kind="recording",
                url=self.library.playable_url(resource),
                gain=self.library.gain(reference),
                entryName=resource.name,
                duration=resource.duration,
            )
            return self.recording_source(
                key, reference, self.server.item_service.now_ms(), selection
            )
        self.remove(key)
        return None

    def ambiance(self, region: AmbianceRegion) -> AmbianceRegion:
        """Attach the current selection to an outgoing region."""
        return region.model_copy(
            update={
                "soundPlayback": self._selection(
                    f"ambiance:{region.id}", region.soundId
                )
            }
        )

    def elevator(self, car: Elevator) -> Elevator:
        """Resolve the two independently assigned sources on a car."""
        return car.model_copy(
            update={
                "soundPlayback": self._selection(f"inside:{car.id}", car.emitSound),
                "outsideSoundPlayback": self._selection(
                    f"outside:{car.id}", car.outsideEmitSound
                ),
            }
        )

    def prepare(self, event: object) -> None:
        """Project changes once before a broadcast and retire deleted sources."""
        if isinstance(event, AmbianceUpsertPacket):
            event.ambiance = self.ambiance(event.ambiance)
        elif isinstance(event, ElevatorUpsertPacket):
            event.elevator = self.elevator(event.elevator)
        elif isinstance(event, AmbianceRemovePacket):
            self.remove(f"ambiance:{event.ambianceId}")
        elif isinstance(event, ElevatorRemovePacket):
            self.remove(f"inside:{event.elevatorId}")
            self.remove(f"outside:{event.elevatorId}")

    async def tick(self) -> None:
        """Visit only active playlist fields and coalesce simultaneous car changes."""
        now = self.server.item_service.now_ms()
        changed = set()
        for key, state in self._states.items():
            entry = state.entries[state.index]
            if (
                entry.kind == "recording"
                and not entry.duration
                and state.index not in state.verified_durations
                and entry.url.startswith(("https://", "http://"))
                and entry.url not in self._unmeasured
                and entry.url not in self._measuring
                and len(self._measuring) < 2
            ):
                self._measuring.add(entry.url)
                self.server._world_tasks.spawn(
                    "playlist-duration", self._measure(entry.url)
                )
            if self.advance_playlist(state, now):
                kind, _, identifier = key.partition(":")
                changed.add((kind == "ambiance", identifier))
        for ambiance, identifier in changed:
            await self._publish(ambiance, identifier)

    async def _measure(self, url: str) -> None:
        """Share a bounded duration check across active fields using the same link."""
        try:
            duration = await asyncio.to_thread(sound_sources.recording_duration, url)
            if duration is None:
                self._unmeasured.add(url)
                return
            for state in self._states.values():
                for i, entry in enumerate(state.entries):
                    if entry.url == url and not entry.duration:
                        state.verified_durations[i] = duration
        finally:
            self._measuring.discard(url)

    def clear(self) -> None:
        """Discard the old world's selection and failed measurements on restore."""
        super().clear()
        self._unmeasured.clear()

    async def _publish(self, ambiance: bool, identifier: str) -> None:
        if ambiance:
            region = self.server.ambiance_service.ambiances.get(identifier)
            if region:
                await self.server.delivery.broadcast(
                    AmbianceUpsertPacket(
                        type="ambiance_upsert", ambiance=with_list_entry(region)
                    )
                )
        else:
            car = self.server.elevator_service.elevators.get(identifier)
            if car:
                await self.server.delivery.broadcast(
                    self.server.elevator_runtime.upsert_packet(car)
                )

    async def refresh(self) -> None:
        """Re-resolve assigned playlists when their library sources change."""
        self._unmeasured.clear()
        for region in tuple(self.server.ambiance_service.ambiances.values()):
            if (
                f"ambiance:{region.id}" in self._states
                or self.ambiance(region).soundPlayback
            ):
                await self._publish(True, region.id)
        for car in tuple(self.server.elevator_service.elevators.values()):
            active = (
                f"inside:{car.id}" in self._states
                or f"outside:{car.id}" in self._states
            )
            projected = self.elevator(car)
            if active or projected.soundPlayback or projected.outsideSoundPlayback:
                await self._publish(False, car.id)
