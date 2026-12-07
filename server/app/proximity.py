"""Indexed, inclusive proximity transitions over authoritative acoustic positions."""

from __future__ import annotations

from collections.abc import Awaitable, Callable
from dataclasses import dataclass
from math import isfinite
from typing import Literal
from inspect import signature, iscoroutinefunction
import logging

from .acoustics import AcousticEvaluator, AcousticPoint
from .spatial_volumes import Bounds, SpatialVolumes
from .world_events import WorldEvent

LOGGER = logging.getLogger(__name__)


@dataclass(eq=False)
class _Watch:
    owner: str
    source_id: str
    point: Callable[[], AcousticPoint | None]
    radius: float
    callback: Callable[[WorldEvent], Awaitable[None]]
    source_actor: Callable[[], str | None] | None
    failed: bool = False

    def read(self) -> tuple[AcousticPoint | None, str | None]:
        point = self.point()
        actor = self.source_actor() if self.source_actor is not None else None
        if point is not None and (
            not isinstance(point, AcousticPoint)
            or not all(isfinite(value) for value in (point.x, point.y, point.z))
        ):
            raise ValueError("A proximity source needs a finite acoustic point.")
        if actor is not None and not isinstance(actor, str):
            raise TypeError("A proximity source carrier must be an actor ID.")
        return point, actor


_Samples = dict[_Watch, tuple[AcousticPoint | None, str | None] | None]


class Proximity:
    """Query local watches on movement and local actors when a source changes.

    Membership includes the spherical boundary and ignores acoustic attenuation:
    proximity describes distance, while sound rendering owns wall transmission.
    Stable watch IDs identify transitions; teardown forgets membership silently.
    """

    def __init__(self) -> None:
        self._watches: dict[str, _Watch] = {}
        self._sources: dict[str, set[str]] = {}
        self._volumes = SpatialVolumes[str]()
        self._actors = SpatialVolumes[str]()
        self._points: dict[str, AcousticPoint] = {}
        self._members: dict[str, set[str]] = {}
        self._occupants: dict[str, set[str]] = {}
        self._anchors: dict[str, set[str]] = {}
        self._attached: dict[str, str] = {}

    def watch(
        self,
        owner: str,
        identity: str,
        *,
        source_id: str,
        point: Callable[[], AcousticPoint | None],
        radius: float,
        callback: Callable[[WorldEvent], Awaitable[None]],
        source_actor: Callable[[], str | None] | None = None,
    ) -> Callable[[], None]:
        """Register an idle watch; subsequent movement/source updates emit crossings.

        Registration establishes no synthetic crossing for actors already nearby.
        Call refresh_source to evaluate current occupants explicitly when needed.
        """
        if identity in self._watches:
            raise ValueError(f"Duplicate proximity identity: {identity}")
        if (
            not owner
            or not identity
            or not source_id
            or not isfinite(radius)
            or radius < 0
        ):
            raise ValueError("Proximity requires stable ownership and a finite radius.")
        if not callable(callback) or not iscoroutinefunction(callback):
            raise TypeError("Proximity callback must be asynchronous.")
        signature(callback).bind(WorldEvent("enter", "actor", identity))
        if iscoroutinefunction(point) or iscoroutinefunction(source_actor):
            raise TypeError("Proximity source providers must be synchronous.")
        signature(point).bind()
        if source_actor is not None:
            signature(source_actor).bind()
        watch = _Watch(owner, source_id, point, radius, callback, source_actor)
        source, source_owner = watch.read()
        bounds = self._point_bounds(source, radius)
        self._watches[identity] = watch
        self._sources.setdefault(source_id, set()).add(identity)
        self._bind_actor(identity, source_owner)
        if bounds is not None:
            self._volumes.upsert(identity, bounds)
        occupants = self._occupants[identity] = set()
        if source is not None and bounds is not None:
            for actor in self._actors.intersecting(bounds):
                if AcousticEvaluator.in_hearing_range(
                    self._points[actor], source, radius
                ):
                    occupants.add(actor)
                    self._members.setdefault(actor, set()).add(identity)

        def release() -> None:
            if self._watches.get(identity) is watch:
                self._release_watch(identity)

        return release

    def _sample(
        self, identity: str, samples: _Samples
    ) -> tuple[AcousticPoint | None, str | None] | None:
        watch = self._watches[identity]
        if watch not in samples:
            try:
                samples[watch] = watch.read()
                watch.failed = False
            except Exception:
                if not watch.failed:
                    LOGGER.exception(
                        "proximity source failed owner=%s identity=%s",
                        watch.owner,
                        identity,
                    )
                watch.failed = True
                samples[watch] = None
        return samples[watch]

    @staticmethod
    def _point_bounds(point: AcousticPoint | None, radius: float) -> Bounds | None:
        if point is None:
            return None
        x, y, z, r = point.x, point.y, point.z, radius
        return Bounds(x - r, y - r, z - r, x + r, y + r, z + r)

    def _bind_actor(self, identity: str, actor: str | None) -> None:
        if self._attached.get(identity) == actor:
            return
        prior = self._attached.pop(identity, None)
        if prior is not None:
            self._anchors[prior].remove(identity)
            if not self._anchors[prior]:
                del self._anchors[prior]
        if actor is not None:
            self._attached[identity] = actor
            self._anchors.setdefault(actor, set()).add(identity)

    async def move(
        self, actor: str, point: AcousticPoint, *, notify: bool = True
    ) -> None:
        """Commit a current actor position, emitting sorted exits before entries."""
        self._points[actor] = point
        self._actors.upsert(
            actor, Bounds(point.x, point.y, point.z, point.x, point.y, point.z)
        )
        affected = {actor}
        samples: _Samples = {}
        for identity in tuple(self._anchors.get(actor, ())):
            self._refresh_watch(identity, affected, samples)
        for identity in sorted(affected):
            if (position := self._points.get(identity)) is not None:
                await self._evaluate(identity, position, samples=samples, notify=notify)

    async def _evaluate(
        self,
        actor: str,
        point: AcousticPoint,
        *,
        samples: _Samples,
        notify: bool = True,
    ) -> None:
        previous = self._members.get(actor, set())
        current = set()
        for key in previous | set(self._volumes.at(point.x, point.y, point.z)):
            sample = self._sample(key, samples)
            if sample is None:
                if key in previous:
                    current.add(key)
            elif sample[0] is not None and AcousticEvaluator.in_hearing_range(
                point, sample[0], self._watches[key].radius
            ):
                current.add(key)
        for key in previous - current:
            self._occupants[key].discard(actor)
        for key in current - previous:
            self._occupants[key].add(actor)
        if current:
            self._members[actor] = current
        else:
            self._members.pop(actor, None)
        if notify:
            await self._crossings(actor, previous, current)

    async def _crossings(
        self, actor: str, previous: set[str], current: set[str]
    ) -> None:
        transitions: tuple[tuple[Literal["exit", "enter"], set[str]], ...] = (
            ("exit", previous - current),
            ("enter", current - previous),
        )
        for kind, identities in transitions:
            for identity in sorted(identities):
                watch = self._watches.get(identity)
                if watch is not None:
                    try:
                        await watch.callback(WorldEvent(kind, actor, identity))
                    except Exception:
                        LOGGER.exception(
                            "proximity observer failed owner=%s", watch.owner
                        )

    async def refresh_source(self, source_id: str) -> None:
        """Reindex one changed source and reevaluate only nearby/previous members."""
        affected: set[str] = set()
        samples: _Samples = {}
        for identity in tuple(self._sources.get(source_id, ())):
            self._refresh_watch(identity, affected, samples)
        for actor in sorted(affected):
            if (point := self._points.get(actor)) is not None:
                await self._evaluate(actor, point, samples=samples)

    def _refresh_watch(
        self, identity: str, affected: set[str], samples: _Samples
    ) -> None:
        sample = self._sample(identity, samples)
        if sample is None:
            return
        source, actor = sample
        self._bind_actor(identity, actor)
        bounds = self._point_bounds(source, self._watches[identity].radius)
        if bounds is not None:
            self._volumes.upsert(identity, bounds)
            affected.update(self._actors.intersecting(bounds))
        else:
            self._volumes.remove(identity)
        affected.update(self._occupants[identity])

    async def remove_actor(self, actor: str) -> None:
        """Emit final exits once, then release the departed actor's indexed state."""
        self._points.pop(actor, None)
        self._actors.remove(actor)
        previous = self._members.pop(actor, set())
        for identity in previous:
            self._occupants[identity].discard(actor)
        await self._crossings(actor, previous, set())

    def _release_watch(self, identity: str) -> None:
        watch = self._watches.pop(identity)
        actor = self._attached.pop(identity, None)
        if actor is not None:
            self._anchors[actor].remove(identity)
            if not self._anchors[actor]:
                del self._anchors[actor]
        self._volumes.remove(identity)
        self._sources[watch.source_id].remove(identity)
        if not self._sources[watch.source_id]:
            del self._sources[watch.source_id]
        for actor in self._occupants.pop(identity, set()):
            members = self._members[actor]
            members.discard(identity)
            if not members:
                del self._members[actor]

    def release(self, owner: str) -> None:
        """Remove watches owned by a deleted item or departing session."""
        for identity, watch in tuple(self._watches.items()):
            if watch.owner == owner:
                self._release_watch(identity)

    def release_source(self, source_id: str) -> None:
        """Retire every watch anchored to a deleted source, regardless of owner."""
        for identity in tuple(self._sources.get(source_id, ())):
            self._release_watch(identity)

    def reset(self) -> None:
        """Forget old-world actors and watches exactly once before restoration seeds them."""
        self._watches.clear()
        self._sources.clear()
        self._volumes.clear()
        self._actors.clear()
        self._points.clear()
        self._members.clear()
        self._occupants.clear()
        self._anchors.clear()
        self._attached.clear()
