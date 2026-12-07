"""Authoritative radio metadata polling runtime."""

from __future__ import annotations

from typing import TYPE_CHECKING

if TYPE_CHECKING:
    from ...runtime_services import RuntimeServices

import asyncio
from collections.abc import Mapping, Awaitable
from http.client import HTTPException, HTTPResponse
from io import BytesIO
import logging
import math
import re
from time import monotonic
from typing import Literal, Protocol
from urllib.parse import urlsplit

from mutagen import File as audio_file, MutagenError  # type: ignore[import-untyped]

from ....runtime_tasks import cancel_and_join
from ....item_service import ItemService
from ....protocol_models.audio import ItemSoundPlayback
from ....protocol_models.items import WorldItem
from ....item_playback import emit_reference
from ....network_security import open_validated_public_url
from ....sound_sources import SoundSourceError, probe_sound

LOGGER = logging.getLogger("chgrid.server")
RADIO_METADATA_POLL_INTERVAL_S = 10.0
RADIO_METADATA_TIMEOUT_S = 6.0
RADIO_METADATA_MAX_CONCURRENCY = 4
RADIO_METADATA_MAX_INTERVAL = 256 * 1024
RECORDING_INSPECTION_MAX_BYTES = 25_000_000
RECORDING_INSPECTION_TIMEOUT_S = 8.0


def _read_until(response: HTTPResponse, count: int, deadline: float) -> bytes:
    """Bound both byte count and elapsed time for upstream audio reads."""

    result = bytearray()
    while len(result) < count:
        if monotonic() >= deadline:
            raise TimeoutError("Audio source read timed out.")
        chunk = response.read1(min(65_536, count - len(result)))
        if not chunk:
            break
        result.extend(chunk)
    return bytes(result)


class RadioRuntimeHost(Protocol):
    """Server operations required by radio metadata polling."""

    @property
    def item_service(self) -> ItemService: ...

    @property
    def items(self) -> Mapping[str, WorldItem]: ...

    def has_listener_in_range(self, item: WorldItem) -> bool: ...

    def sound_playback(self, item: WorldItem) -> ItemSoundPlayback | None: ...

    async def playback_tick(self) -> None: ...

    async def playback_source_failed(self, item: WorldItem, sequence: int) -> None: ...

    async def playback_duration_verified(
        self, item: WorldItem, sequence: int, duration: float
    ) -> None: ...

    def request_state_save(self) -> None: ...

    async def broadcast_item(self, item: WorldItem) -> None: ...


class RadioRuntime:
    """Own radio metadata fetching, polling, and item updates."""

    def __init__(self, host: RadioRuntimeHost) -> None:
        """Create an idle radio runtime bound to authoritative item state."""

        self.host = host
        self._task: asyncio.Task[None] | None = None
        self._playback_task: asyncio.Task[None] | None = None
        self._metadata_semaphore = asyncio.Semaphore(RADIO_METADATA_MAX_CONCURRENCY)
        self._confirmed_recordings: dict[str, int] = {}

    @property
    def items(self) -> Mapping[str, WorldItem]:
        """Return the current authoritative item mapping."""

        return self.host.items

    @property
    def item_service(self) -> ItemService:
        """Return item persistence used for metadata updates."""

        return self.host.item_service

    @staticmethod
    def clear_playing_metadata(item: WorldItem) -> None:
        """Remove station text when its active source changes."""
        item.params.update(stationName="", nowPlaying="")

    def prepare_duplicate(self, client, item: WorldItem) -> None:
        """Discard observed metadata when creating an independently playing copy."""
        item.params.update(stationName="", nowPlaying="")

    async def before_secondary_use(
        self, services: RuntimeServices, client, secondary_item: WorldItem
    ) -> bool:
        """Resolve playlist selection and refresh radio metadata before inspection."""
        source = services.sound_playback(secondary_item)
        if (
            secondary_item.params.get("enabled") is not False
            and source is not None
            and source.kind == "playlist"
            and source.url is None
        ):
            await services.send_result(
                client,
                True,
                "secondary_use",
                "No playlist entry is playing.",
                secondary_item.id,
            )
            return True
        if (
            source is not None
            and source.entryName
            and secondary_item.params.get("enabled") is not False
            and not (
                secondary_item.params.get("stationName")
                or secondary_item.params.get("nowPlaying")
            )
        ):
            await services.send_result(
                client,
                True,
                "secondary_use",
                f"Selected {source.entryName}.",
                secondary_item.id,
            )
            return True
        if not (
            str(secondary_item.params.get("stationName", "")).strip()
            or str(secondary_item.params.get("nowPlaying", "")).strip()
        ):
            stream_url = self.source_url(secondary_item)
            if stream_url:
                metadata = await self.fetch_metadata_safely(stream_url)
                await self.apply_metadata(
                    [(secondary_item, source.sequence if source else None)],
                    metadata,
                    stream_url,
                )
        return False

    def start(self) -> None:
        """Start background metadata polling."""

        if self._task is None or self._task.done():
            self._task = asyncio.create_task(self._run_radio_metadata_loop())
        if self._playback_task is None or self._playback_task.done():
            self._playback_task = asyncio.create_task(self._run_playback_clock())

    def shutdown(self) -> Awaitable[None]:
        """Cancel and await background metadata polling."""

        tasks = [task for task in (self._task, self._playback_task) if task is not None]
        self._task = None
        self._playback_task = None
        self._confirmed_recordings.clear()
        return cancel_and_join(tasks)

    def source_url(self, item: WorldItem) -> str:
        """Return the current stream URL, if the item needs station metadata."""

        selected = self.host.sound_playback(item)
        if selected is not None:
            if (selected.entryKind or selected.kind) == "stream":
                return selected.url or ""
            return ""
        reference = emit_reference(item)
        return reference if reference.startswith(("http://", "https://")) else ""

    @staticmethod
    def _fetch_stream_metadata(stream_url: str) -> tuple[str, str]:
        """Read ICY headers/metadata from a stream URL and return station/title."""

        if not stream_url:
            return "", ""
        deadline = monotonic() + RADIO_METADATA_TIMEOUT_S
        with open_validated_public_url(
            stream_url,
            headers={"Icy-MetaData": "1", "User-Agent": "ChatGrid"},
            timeout=RADIO_METADATA_TIMEOUT_S,
        ) as (_, response):
            if response.status not in (200, 206):
                raise OSError(f"Station returned HTTP {response.status}.")
            station = str(
                response.headers.get("icy-name")
                or response.headers.get("ice-name")
                or ""
            ).strip()
            title = ""
            metaint_raw = response.headers.get("icy-metaint")
            if metaint_raw:
                metaint = int(metaint_raw)
                if 0 < metaint <= RADIO_METADATA_MAX_INTERVAL:
                    _read_until(response, metaint, deadline)
                    meta_len_byte = _read_until(response, 1, deadline)
                    if meta_len_byte:
                        meta_length = meta_len_byte[0] * 16
                        if meta_length > 0:
                            meta = _read_until(response, meta_length, deadline).decode(
                                errors="ignore"
                            )
                            match = re.search(r"StreamTitle='(.*?)';", meta)
                            if match:
                                title = match.group(1).strip()
            return station[:160], title[:200]

    async def fetch_metadata_safely(self, stream_url: str) -> tuple[str, str] | None:
        """Fetch one stream without allowing upstream failure to escape."""

        try:
            async with self._metadata_semaphore:
                return await asyncio.to_thread(self._fetch_stream_metadata, stream_url)
        except Exception:
            hostname = urlsplit(stream_url).hostname or "invalid"
            LOGGER.warning(
                "radio metadata fetch failed host=%s", hostname, exc_info=True
            )
            return None

    async def apply_metadata(
        self,
        radios: list[tuple[WorldItem, int | None]],
        metadata: tuple[str, str] | None,
        source_url: str,
    ) -> None:
        """Apply one successful metadata result to matching radio items."""

        if metadata is None:
            return
        station_name, now_playing = metadata
        for item, sequence in radios:
            current = self.host.sound_playback(item)
            if (
                self.items.get(item.id) is not item
                or self.source_url(item) != source_url
                or (current.sequence if current else None) != sequence
            ):
                continue
            current_station = str(item.params.get("stationName", "")).strip()
            current_playing = str(item.params.get("nowPlaying", "")).strip()
            if station_name == current_station and now_playing == current_playing:
                continue
            item.params["stationName"] = station_name
            item.params["nowPlaying"] = now_playing
            item.updatedAt = self.item_service.now_ms()
            item.updatedBy = "system"
            item.updatedByName = "system"
            item.version += 1
            self.host.request_state_save()
            await self.host.broadcast_item(item)

    async def refresh_once(self) -> None:
        """Refresh stream metadata and check selected playlist recordings."""

        radios_by_stream: dict[str, list[tuple[WorldItem, int | None]]] = {}
        recordings_by_url: dict[tuple[str, bool], list[tuple[WorldItem, int]]] = {}
        self._confirmed_recordings = {
            item_id: sequence
            for item_id, sequence in self._confirmed_recordings.items()
            if item_id in self.items
        }
        for item in self.items.values():
            selected = self.host.sound_playback(item)
            if (
                (
                    item.type != "radio_station"
                    and not (selected and selected.kind == "playlist")
                )
                or not bool(item.params.get("enabled", True))
                or not self.host.has_listener_in_range(item)
            ):
                continue
            if (
                selected is not None
                and selected.kind == "playlist"
                and selected.entryKind == "recording"
                and selected.url
                and selected.sequence is not None
                and self._confirmed_recordings.get(item.id) != selected.sequence
            ):
                recordings_by_url.setdefault(
                    (selected.url, selected.duration is None), []
                ).append((item, selected.sequence))
            stream_url = self.source_url(item)
            if stream_url:
                radios_by_stream.setdefault(stream_url, []).append(
                    (item, selected.sequence if selected else None)
                )

        stream_urls = list(radios_by_stream)
        results = await asyncio.gather(
            *(self.fetch_metadata_safely(url) for url in stream_urls)
        )
        for stream_url, metadata in zip(stream_urls, results, strict=True):
            pending = radios_by_stream[stream_url]
            if metadata is None:
                selections = [
                    (item, sequence)
                    for item, sequence in pending
                    if sequence is not None
                ]
                if selections and not await self._can_play(stream_url, "stream"):
                    for item, sequence in selections:
                        await self.host.playback_source_failed(item, sequence)
            else:
                await self.apply_metadata(
                    [
                        (item, sequence)
                        for item, sequence in pending
                        if item.type == "radio_station"
                    ],
                    metadata,
                    stream_url,
                )
        recording_results = await asyncio.gather(
            *(
                self._inspect_recording(url, measure_duration)
                for url, measure_duration in recordings_by_url
            )
        )
        for recordings, (playable, duration) in zip(
            recordings_by_url.values(), recording_results, strict=True
        ):
            for item, sequence in recordings:
                if playable:
                    self._confirmed_recordings[item.id] = sequence
                    if duration is not None:
                        await self.host.playback_duration_verified(
                            item, sequence, duration
                        )
                else:
                    await self.host.playback_source_failed(item, sequence)

    async def _can_play(self, url: str, kind: Literal["recording", "stream"]) -> bool:
        try:
            async with self._metadata_semaphore:
                await asyncio.to_thread(probe_sound, url, kind)
        except SoundSourceError:
            return False
        return True

    @staticmethod
    def _recording_duration(url: str) -> float | None:
        """Measure a bounded recording without retaining its bytes or trusting a listener."""

        deadline = monotonic() + RECORDING_INSPECTION_TIMEOUT_S
        try:
            with open_validated_public_url(url, timeout=3) as (
                _,
                response,
            ):
                if response.status != 200:
                    return None
                advertised_length = response.headers.get("Content-Length", "")
                if (
                    advertised_length.isdecimal()
                    and int(advertised_length) > RECORDING_INSPECTION_MAX_BYTES
                ):
                    return None
                data = _read_until(
                    response, RECORDING_INSPECTION_MAX_BYTES + 1, deadline
                )
                if len(data) > RECORDING_INSPECTION_MAX_BYTES:
                    return None
                if advertised_length.isdecimal() and len(data) != int(
                    advertised_length
                ):
                    return None
            recording = audio_file(BytesIO(data))
            duration = (
                float(getattr(recording.info, "length", 0))
                if recording is not None
                else 0.0
            )
            return (
                duration if math.isfinite(duration) and 0 < duration <= 86400 else None
            )
        except (OSError, ValueError, MutagenError, EOFError, HTTPException):
            return None

    async def _inspect_recording(
        self, url: str, measure_duration: bool
    ) -> tuple[bool, float | None]:
        duration = None
        if measure_duration:
            async with self._metadata_semaphore:
                duration = await asyncio.to_thread(self._recording_duration, url)
        if duration is not None:
            return True, duration
        return await self._can_play(url, "recording"), None

    async def _run_playback_clock(self) -> None:
        """Tick finite selections without waiting for the slower stream probes."""

        while True:
            try:
                await self.host.playback_tick()
            except Exception:
                LOGGER.exception("playlist playback clock failed")
            await asyncio.sleep(0.25)

    async def _run_radio_metadata_loop(self) -> None:
        """Background polling loop that refreshes radio now-playing metadata."""

        try:
            while True:
                try:
                    await self.refresh_once()
                except Exception:
                    LOGGER.exception("radio metadata polling cycle failed")
                await asyncio.sleep(RADIO_METADATA_POLL_INTERVAL_S)
        except asyncio.CancelledError:
            return


def create_runtime(host: RuntimeServices) -> RadioRuntime:
    """Bind this package runtime to shared authoritative item services."""
    return RadioRuntime(host)
