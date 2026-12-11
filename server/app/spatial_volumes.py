"""Bounded hierarchical spatial buckets for audible volumes and world rectangles."""

from __future__ import annotations

from dataclasses import dataclass
from math import floor, isfinite, log2, ceil
from typing import Generic, TypeVar

Key = TypeVar("Key")


@dataclass(frozen=True)
class Bounds:
    """Inclusive world bounds; degenerate bounds represent a point or surface."""

    min_x: float
    min_y: float
    min_z: float
    max_x: float
    max_y: float
    max_z: float

    def __post_init__(self) -> None:
        """Reject invalid geometry before it can allocate index buckets."""
        if not all(isfinite(value) for value in self.__dict__.values()):
            raise ValueError("Spatial bounds must be finite.")
        if (
            self.min_x > self.max_x
            or self.min_y > self.max_y
            or self.min_z > self.max_z
        ):
            raise ValueError("Spatial bounds must be ordered.")

    def contains(self, x: float, y: float, z: float) -> bool:
        """Include boundaries identically for positive and negative coordinates."""
        return (
            self.min_x <= x <= self.max_x
            and self.min_y <= y <= self.max_y
            and self.min_z <= z <= self.max_z
        )

    def intersects(self, other: Bounds) -> bool:
        """Include touching boundaries when finding affected sources or paths."""
        return not (
            self.max_x < other.min_x
            or self.min_x > other.max_x
            or self.max_y < other.min_y
            or self.min_y > other.max_y
            or self.max_z < other.min_z
            or self.min_z > other.max_z
        )

    def nearest_point(self, x: float, y: float, z: float) -> tuple[float, float, float]:
        """Clamp each coordinate to the nearest point in this inclusive volume."""
        return (
            max(self.min_x, min(self.max_x, x)),
            max(self.min_y, min(self.max_y, y)),
            max(self.min_z, min(self.max_z, z)),
        )


class SpatialVolumes(Generic[Key]):
    """Index each volume in at most eight cells, regardless of its world span.

    Volumes choose the smallest power-of-two cell size at least as large as
    their longest span. A point query visits one bucket per occupied level.
    Large rectangles therefore do not expand into millions of fine cells.
    """

    def __init__(self, cell_size: float = 16) -> None:
        """Use a finite positive base size shared by nearby world objects."""
        if not isfinite(cell_size) or cell_size <= 0:
            raise ValueError("Cell size must be finite and positive.")
        self._size = cell_size
        self._entries: dict[
            Key, tuple[Bounds, int, tuple[tuple[int, int, int], ...]]
        ] = {}
        self._levels: dict[int, dict[tuple[int, int, int], set[Key]]] = {}

    def __len__(self) -> int:
        return len(self._entries)

    def upsert(self, key: Key, bounds: Bounds) -> None:
        """Replace one object's membership without rebuilding unrelated buckets."""
        previous = self._entries.get(key)
        if previous is not None and previous[0] == bounds:
            return
        self.remove(key)
        span = max(
            bounds.max_x - bounds.min_x,
            bounds.max_y - bounds.min_y,
            bounds.max_z - bounds.min_z,
        )
        level = max(0, ceil(log2(span / self._size))) if span > self._size else 0
        size = self._size * 2**level
        cells = tuple(
            (x, y, z)
            for x in range(floor(bounds.min_x / size), floor(bounds.max_x / size) + 1)
            for y in range(floor(bounds.min_y / size), floor(bounds.max_y / size) + 1)
            for z in range(floor(bounds.min_z / size), floor(bounds.max_z / size) + 1)
        )
        buckets = self._levels.setdefault(level, {})
        for cell in cells:
            buckets.setdefault(cell, set()).add(key)
        self._entries[key] = bounds, level, cells

    def remove(self, key: Key) -> None:
        """Release empty buckets and levels when a source leaves or moves."""
        previous = self._entries.pop(key, None)
        if previous is None:
            return
        _, level, cells = previous
        buckets = self._levels[level]
        for cell in cells:
            occupants = buckets[cell]
            occupants.remove(key)
            if not occupants:
                del buckets[cell]
        if not buckets:
            del self._levels[level]

    def at(self, x: float, y: float, z: float) -> set[Key]:
        """Return exact volume matches using only local buckets at each level."""
        candidates: set[Key] = set()
        for level, buckets in self._levels.items():
            size = self._size * 2**level
            cell = floor(x / size), floor(y / size), floor(z / size)
            candidates.update(buckets.get(cell, ()))
        return {key for key in candidates if self._entries[key][0].contains(x, y, z)}

    def clear(self) -> None:
        """Discard an old world atomically before restoration repopulates it."""
        self._entries.clear()
        self._levels.clear()

    def intersecting(self, bounds: Bounds) -> set[Key]:
        """Find intersecting volumes without expanding a huge query into fine cells.

        At each level visit whichever is smaller: the query's cell rectangle or
        the occupied buckets. Exact bounds filtering removes bucket false hits.
        """
        candidates: set[Key] = set()
        for level, buckets in self._levels.items():
            size = self._size * 2**level
            starts = tuple(
                floor(value / size)
                for value in (bounds.min_x, bounds.min_y, bounds.min_z)
            )
            ends = tuple(
                floor(value / size)
                for value in (bounds.max_x, bounds.max_y, bounds.max_z)
            )
            count = (
                (ends[0] - starts[0] + 1)
                * (ends[1] - starts[1] + 1)
                * (ends[2] - starts[2] + 1)
            )
            if count <= len(buckets):
                for x in range(starts[0], ends[0] + 1):
                    for y in range(starts[1], ends[1] + 1):
                        for z in range(starts[2], ends[2] + 1):
                            candidates.update(buckets.get((x, y, z), ()))
            else:
                for cell, occupants in buckets.items():
                    if all(
                        starts[axis] <= cell[axis] <= ends[axis] for axis in range(3)
                    ):
                        candidates.update(occupants)
        return {key for key in candidates if self._entries[key][0].intersects(bounds)}
