"""Nearest-first ordering of World Builder structures from one standing point.

World Builder lists and landmark readouts share this order. It is computed
once when a list is opened, never on every step.
"""

from collections.abc import Iterable
from dataclasses import dataclass
from typing import Literal

from .protocol_models.spaces import (
    AmbianceRegion,
    Elevator,
    Incline,
    NamedRegion,
    Platform,
    Travelator,
    WallDoor,
    WallStructure,
)


@dataclass(frozen=True)
class DoorLandmark:
    """A doorway, located on its own edge of its parent wall."""

    wall: WallStructure
    door: WallDoor

    @property
    def id(self) -> str:
        """The door's own id; the wall is its parent."""
        return self.door.id


LandmarkKind = Literal[
    "platform",
    "region",
    "ambiance",
    "wall",
    "door",
    "travelator",
    "incline",
    "elevator",
]
Landmark = (
    DoorLandmark
    | Platform
    | NamedRegion
    | AmbianceRegion
    | WallStructure
    | Travelator
    | Incline
    | Elevator
)
Point = tuple[float, float, float]


def _clamp(value: float, low: int, high: int) -> float:
    return max(min(low, high), min(value, max(low, high)))


def _squared(a: Point, b: Point) -> float:
    return sum((p - q) ** 2 for p, q in zip(a, b))


def nearest_point(entity: Landmark, x: float, y: float, z: float) -> Point:
    """Return the point of the entity's own geometry nearest to x, y, z.

    A door is the edge it sits on. An elevator counts by its served stops (all stops when every one is
    bypassed), an incline by its climb steps, a wall by its run of squares
    and a region or ambiance by its full volume.
    """
    here = (x, y, z)
    if isinstance(entity, DoorLandmark):
        wall, offset = entity.wall, entity.door.offset
        if wall.orientation == "horizontal":
            return (wall.startX + offset, wall.startY, wall.floorZ)
        return (wall.startX, wall.startY + offset, wall.floorZ)
    if isinstance(entity, Elevator):
        stops = entity.served or entity.stops
        return min(((s.x, s.y, s.z) for s in stops), key=lambda p: _squared(p, here))
    if isinstance(entity, Incline):
        steps = (
            (*entity.xy_at(p), entity.z_at(p)) for p in range(entity.travelSteps + 1)
        )
        return min(steps, key=lambda p: _squared(p, here))
    if isinstance(entity, (NamedRegion, AmbianceRegion)):
        return entity.bounds().nearest_point(x, y, z)
    if isinstance(entity, WallStructure):
        end = entity.length - 1
        if entity.orientation == "horizontal":
            return (
                _clamp(x, entity.startX, entity.startX + end),
                entity.startY,
                entity.floorZ,
            )
        return (
            entity.startX,
            _clamp(y, entity.startY, entity.startY + end),
            entity.floorZ,
        )
    floor = entity.z if isinstance(entity, Platform) else entity.floorZ
    return (
        _clamp(x, entity.startX, entity.endX),
        _clamp(y, entity.startY, entity.endY),
        floor,
    )


def landmark_name(entity: Landmark) -> str:
    """The name a landmark is listed and announced by."""
    if isinstance(entity, DoorLandmark):
        return entity.door.title
    return entity.title if isinstance(entity, WallStructure) else entity.name


def ordered(
    entities: Iterable[tuple[LandmarkKind, Landmark]], x: float, y: float, z: float
) -> list[tuple[LandmarkKind, Landmark, Point]]:
    """Order landmarks nearest first, then by name, kind and id for ties."""
    rows = [(kind, e, nearest_point(e, x, y, z)) for kind, e in entities]
    return sorted(
        rows,
        key=lambda row: (
            _squared(row[2], (x, y, z)),
            landmark_name(row[1]).casefold(),
            row[0],
            row[1].id,
        ),
    )
