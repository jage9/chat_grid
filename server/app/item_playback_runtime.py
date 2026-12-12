"""One shared playlist clock and world integration for all playback-capable types."""

from collections.abc import Awaitable, Callable, Mapping
from dataclasses import dataclass
import logging

from .item_playback import ItemPlayback
from .protocol_models.audio import ItemSoundPlayback
from .protocol_models.items import WorldItem
from .runtime_tasks import RuntimeTasks
from .sound_library import SoundLibrary

LOGGER = logging.getLogger(__name__)


@dataclass(frozen=True)
class PlaybackCallbacks:
    """Narrow world operations; callbacks always resolve the current restored map."""

    items: Callable[[], Mapping[str, WorldItem]]
    now_ms: Callable[[], int]
    broadcast_item: Callable[[WorldItem], Awaitable[None]]
    clear_metadata: Callable[[WorldItem], None]


class ItemPlaybackRuntime(ItemPlayback):
    """Share playback state and one clock across explicitly registered type owners."""

    def __init__(self, library: SoundLibrary, callbacks: PlaybackCallbacks) -> None:
        super().__init__(library)
        self._callbacks = callbacks
        self._declared: set[str] = set()
        self._owners: set[str] = set()
        self._work = RuntimeTasks()
        self.tick_world: Callable[[], Awaitable[None]] | None = None

    def declare(self, kind: str) -> Callable[[], None]:
        """Acquire idle type registration, which is released by the package scope."""
        if kind in self._declared:
            raise ValueError(f"Duplicate playback owner for item type {kind}.")
        self._declared.add(kind)

        def release() -> None:
            self._declared.discard(kind)

        return release

    def start_owner(self, kind: str) -> None:
        """Start the shared clock once, independently of any particular package."""
        if kind not in self._declared:
            raise ValueError(f"Unregistered playback owner {kind}.")
        if kind in self._owners:
            return
        first = not self._owners
        self._owners.add(kind)
        if first:
            try:
                self._work.periodic(
                    "playback",
                    0.25,
                    self.tick,
                    first="immediate",
                    cadence="fixed_delay",
                    on_error=lambda error: LOGGER.error(
                        "playlist playback clock failed", exc_info=error
                    ),
                )
            except BaseException:
                self._owners.remove(kind)
                raise

    def stop_owner(self, kind: str) -> Awaitable[None]:
        """Release one active owner; the final owner cancels the clock before yielding."""
        self._owners.discard(kind)
        if not self._owners:
            self.clear()
            return self._work.close()
        return self._idle()

    @staticmethod
    async def _idle() -> None:
        pass

    def source(self, item: WorldItem, now: int) -> ItemSoundPlayback | None:
        """Project a source only for a type that explicitly composes playback."""
        if item.type not in self._declared:
            self._states.pop(item.id, None)
            return None
        return super().source(item, now)

    async def tick(self) -> None:
        """Advance every active owner's finite tracks once per shared clock turn."""
        if self.tick_world:
            await self.tick_world()
        for item in tuple(self._callbacks.items().values()):
            if (
                item.type in self._owners
                and self._callbacks.items().get(item.id) is item
                and self.advance_if_due(item, self._callbacks.now_ms())
            ):
                self._callbacks.clear_metadata(item)
                await self._callbacks.broadcast_item(item)

    async def source_failed(self, item: WorldItem, sequence: int) -> None:
        """Apply a verified source failure only to the current world item."""
        if self._callbacks.items().get(item.id) is item and self.report_failure(
            item, sequence, self._callbacks.now_ms()
        ):
            self._callbacks.clear_metadata(item)
            await self._callbacks.broadcast_item(item)

    async def duration_verified(
        self, item: WorldItem, sequence: int, duration: float
    ) -> None:
        """Install a measured duration without restarting the active selection."""
        now = self._callbacks.now_ms()
        if self._callbacks.items().get(item.id) is item and self.verify_duration(
            item, sequence, duration, now
        ):
            if self.advance_if_due(item, now):
                self._callbacks.clear_metadata(item)
            await self._callbacks.broadcast_item(item)
