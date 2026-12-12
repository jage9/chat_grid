"""Spaces packet and data contracts."""

from __future__ import annotations

from math import floor
from typing import Annotated, Literal
from pydantic import (
    BaseModel,
    ConfigDict,
    Field,
    FiniteFloat,
    StrictInt,
    StringConstraints,
    field_validator,
    model_validator,
)
from .audio import EffectStage, ElevatorAcousticPhase, ItemSoundPlayback
from ..spatial_volumes import Bounds
from .common import (
    Action,
    BuilderProjection,
    CARDINAL_VECTORS,
    CardinalDirection,
    DEFAULT_TRAVELATOR_SECONDS_PER_SQUARE,
    DEFAULT_TRAVEL_TIME_MS,
    BasePacket,
    ElevatorControls,
    TravelTimeMs,
    TravelatorSecondsPerSquare,
    WorldCoordinate,
)


class WallDoor(BaseModel):
    """Client-safe authored properties and current state of one doorway.

    A door opens its wall edge at one exact elevation, `z`, inside the wall's
    vertical span; the rest of a tall wall stays solid above and below it.
    """

    id: str
    offset: StrictInt = Field(ge=0)
    z: WorldCoordinate
    title: str = Field(default="Door", min_length=1, max_length=80)
    isOpen: bool = False
    isLocked: bool = False
    unlockMode: Literal["none", "keypad"] = "none"
    keypadSides: Literal["both", "negative", "positive"] = "both"
    pinRequiredFor: Literal["unlock", "lock", "both"] = "unlock"
    unlockTimeoutSeconds: StrictInt = Field(default=10, ge=0, le=300)
    unlockDeadlineMs: StrictInt | None = None
    hasPin: bool = False
    revision: StrictInt = Field(default=0, ge=0)
    listEntry: Action | None = None


class FootstepSet(BaseModel):
    """One installed footstep directory and its client-safe sample URLs."""

    id: str
    title: str
    urls: list[str]


class Platform(BaseModel):
    """One named flat standing surface with inclusive integer coordinates."""

    id: str = Field(min_length=1, max_length=128)
    name: str = Field(min_length=1, max_length=100)
    startX: WorldCoordinate
    startY: WorldCoordinate
    endX: WorldCoordinate
    endY: WorldCoordinate
    z: WorldCoordinate
    footstepSet: str = Field(
        default="default",
        min_length=1,
        max_length=100,
        pattern=r"^[A-Za-z0-9][A-Za-z0-9_-]*$",
    )
    teleportable: bool = True
    travelTimeMs: TravelTimeMs = DEFAULT_TRAVEL_TIME_MS
    editor: BuilderProjection | None = None
    effects: list[EffectStage] = Field(default_factory=list, max_length=12)
    environmentPriority: StrictInt = Field(default=0, ge=-1000, le=1000)
    listEntry: Action | None = None

    def contains(self, x: int, y: int, z: int) -> bool:
        """Return whether the cell lies on this platform, including its edges."""
        return (
            self.z == z
            and self.startX <= x <= self.endX
            and self.startY <= y <= self.endY
        )


# Directed unit crossing (x, y, next_x, next_y, elevation).
WallMove = tuple[int, int, int, int, float]


def wall_cell(position: float) -> int:
    """Choose the cell beside a wall, with half-cell ties on its positive side."""
    return floor(position + 0.5)


def crossing_elevation(
    start: float, end: float, start_z: float, end_z: float, plane: float
) -> float:
    """Interpolate a path in tenths at a wall plane, returning world elevation.

    Weight both endpoints before dividing to keep exact contacts with a wall
    boundary or a single-elevation door exact in both travel directions.
    """
    return ((end - plane) * start_z + (plane - start) * end_z) / (10 * (end - start))


class WallStructure(BaseModel):
    """One editable wall run stored separately from world items.

    The run occupies `length` unit edges from its start anchor and blocks
    every crossing whose elevation lies in the inclusive `startZ`..`endZ` span.
    """

    id: str
    startZ: WorldCoordinate
    endZ: WorldCoordinate
    startX: int
    startY: int
    orientation: Literal["horizontal", "vertical"]
    length: int = Field(ge=1)
    title: str = Field(default="Wall", min_length=1, max_length=80)
    movementBlocked: bool = True
    soundTransmission: float = Field(default=0.0, ge=0.0, le=1.0)
    occlusionLowpassHz: int = Field(default=800, ge=20, le=20_000)
    preset: str = Field(default="solid", min_length=1, max_length=40)
    contactSound: str = "/sounds/wall.ogg"
    doors: list[WallDoor] = Field(default_factory=list)
    listEntry: Action | None = None
    doorActions: list[Action] | None = None

    @model_validator(mode="after")
    def ordered_elevations(self) -> WallStructure:
        """Reject a span whose top lies below its bottom."""
        if self.startZ > self.endZ:
            raise ValueError("A wall's top elevation cannot be below its bottom.")
        return self

    def covers(self, z: float) -> bool:
        """Return whether a crossing at elevation z meets this wall's span."""
        return self.startZ <= z <= self.endZ

    def edge_position(self, offset: int) -> tuple[int, int]:
        """Return the x, y anchor of one unit edge along a run."""
        horizontal = self.orientation == "horizontal"
        return (
            self.startX + (offset if horizontal else 0),
            self.startY + (0 if horizontal else offset),
        )

    def door_at(self, x: int, y: int, z: float) -> WallDoor | None:
        """Find a doorway at this elevation along a known crossing of this run."""
        offset = (
            x - self.startX if self.orientation == "horizontal" else y - self.startY
        )
        return next(
            (door for door in self.doors if door.offset == offset and door.z == z),
            None,
        )


def migrate_saved_wall(entry: object) -> object:
    """Translate a saved single-floor wall only at an explicit dataset restore boundary.

    Earlier walls stored `floorZ` and an unused acoustic `height`. They blocked
    movement and sound on their floor alone, so they become one-plane spans and
    their doors take that floor.
    """
    if not isinstance(entry, dict) or "floorZ" not in entry or "startZ" in entry:
        return entry
    values = {key: value for key, value in entry.items() if key != "height"}
    elevation = values.pop("floorZ")
    values.update(startZ=elevation, endZ=elevation)
    doors = values.get("doors")
    if isinstance(doors, list):
        values["doors"] = [
            {"z": elevation, **door} if isinstance(door, dict) else door
            for door in doors
        ]
    return values


class RegionVolume(BaseModel):
    """Canonical inclusive signed bounds shared by named and sounding volumes."""

    startX: WorldCoordinate
    startY: WorldCoordinate
    startZ: WorldCoordinate
    endX: WorldCoordinate
    endY: WorldCoordinate
    endZ: WorldCoordinate

    @model_validator(mode="after")
    def ordered_bounds(self) -> RegionVolume:
        """Reject reversed bounds before authoring, indexing or publication."""
        if (
            self.startX > self.endX
            or self.startY > self.endY
            or self.startZ > self.endZ
        ):
            raise ValueError("Region must have a positive area and ordered elevations.")
        return self

    def bounds(self) -> Bounds:
        """Return the exact inclusive volume used by membership and acoustic queries."""
        return Bounds(
            self.startX, self.startY, self.startZ, self.endX, self.endY, self.endZ
        )


def migrate_saved_region_bounds(entry: object) -> object:
    """Translate legacy saved planes only at an explicit dataset restore boundary."""
    if (
        not isinstance(entry, dict)
        or "floorZ" not in entry
        or "startZ" in entry
        or "endZ" in entry
    ):
        return entry
    values = dict(entry)
    elevation = values.pop("floorZ")
    values.update(startZ=elevation, endZ=elevation)
    for axis in ("X", "Y"):
        start, end = "start" + axis, "end" + axis
        if type(values.get(start)) is int and type(values.get(end)) is int:
            values[start], values[end] = (
                min(values[start], values[end]),
                max(values[start], values[end]),
            )
    return values


class AmbianceRegion(RegionVolume):
    """Server-owned inclusive volume carrying one looping sound source."""

    id: str = Field(min_length=1, max_length=128)
    name: str = Field(min_length=1, max_length=100)
    soundId: str = Field(min_length=1, max_length=128)
    soundPlayback: ItemSoundPlayback | None = None
    volume: StrictInt = Field(default=25, ge=0, le=100)
    fadeDistance: FiniteFloat = Field(default=5.0, ge=0.0, le=100.0)
    effects: list[EffectStage] = Field(default_factory=list, max_length=12)
    listEntry: Action | None = None


class NamedRegion(RegionVolume):
    """Server-owned inclusive volume describing a named place."""

    id: str = Field(min_length=1, max_length=128)
    name: str = Field(min_length=1, max_length=100)
    editor: BuilderProjection | None = None
    effects: list[EffectStage] = Field(default_factory=list, max_length=12)
    environmentPriority: StrictInt = Field(default=0, ge=-1000, le=1000)
    listEntry: Action | None = None


ChannelRegionOutput = Literal["none", "named region", "input region"]
ChannelOutside = Literal["this floor", "everywhere", "nowhere"]


class AudioChannel(BaseModel):
    """A named routing destination: what its inputs send, its outputs play.

    Inputs are microphones, transmitting emitters and rule sounds; outputs are
    items receiving the channel and, optionally, a region. ``regionOutput``
    plays the channel evenly in a named region or in each input's own region;
    ``outside`` decides where an input outside every named region is heard.
    """

    id: str = Field(min_length=1, max_length=128)
    name: str = Field(min_length=1, max_length=100)
    volume: StrictInt = Field(default=100, ge=0, le=100)
    regionOutput: ChannelRegionOutput = "none"
    region: str = Field(default="", max_length=100)
    outside: ChannelOutside = "this floor"
    editor: BuilderProjection | None = None
    listEntry: Action | None = None


class Travelator(BaseModel):
    """One-cell-wide straight moving sidewalk with ordered endpoints."""

    id: str = Field(min_length=1, max_length=128)
    name: str = Field(min_length=1, max_length=100)
    floorZ: WorldCoordinate
    startX: WorldCoordinate
    startY: WorldCoordinate
    endX: WorldCoordinate
    endY: WorldCoordinate
    secondsPerSquare: TravelatorSecondsPerSquare = DEFAULT_TRAVELATOR_SECONDS_PER_SQUARE
    listEntry: Action | None = None

    def contains(self, x: int, y: int, z: int) -> bool:
        """Return whether a world cell belongs to the inclusive belt."""
        return (
            z == self.floorZ
            and min(self.startX, self.endX) <= x <= max(self.startX, self.endX)
            and min(self.startY, self.endY) <= y <= max(self.startY, self.endY)
        )

    @property
    def direction(self) -> tuple[int, int]:
        """Return the cardinal movement vector from entrance to exit."""
        return (
            (self.endX > self.startX) - (self.endX < self.startX),
            (self.endY > self.startY) - (self.endY < self.startY),
        )


MAX_ELEVATOR_STOPS = 100
ElevatorState = Literal["idle", "moving", "opening", "arriving", "door_open", "closing"]


class ElevatorStop(BaseModel):
    """One landing a car serves, identified independently of its coordinates."""

    id: str = Field(min_length=1, max_length=64)
    x: WorldCoordinate
    y: WorldCoordinate
    z: WorldCoordinate
    # A bypassed stop is a waypoint: the car passes it but never stops there.
    bypass: bool = False
    # Announced instead of the floor's name when set, such as Lobby.
    name: Annotated[str, StringConstraints(strip_whitespace=True, max_length=100)] = ""


class ElevatorLive(BaseModel):
    """The car's current state, sent to clients and never saved."""

    state: ElevatorState = "idle"
    doorOpen: bool = False
    targetStopId: str | None = None
    requestedStopIds: list[str] = Field(default_factory=list)
    # The car's square while it travels between stops.
    travelX: int | None = None
    travelY: int | None = None
    travelZ: int | None = None
    acousticPhase: ElevatorAcousticPhase | None = None
    controls: ElevatorControls | None = None


class Elevator(BaseModel):
    """A World Builder car that carries riders between ordered stops.

    The car travels the stops in list order, in straight lines between them, so
    a route can climb a shaft, cross a floor or run diagonally. `landingStopId`
    is where the car last parked.
    """

    # A valid route for generated wire fixtures, which can't infer the rules below.
    model_config = ConfigDict(
        json_schema_extra={
            "examples": [
                {
                    "stops": [
                        {"id": "lobby", "x": 1, "y": 1, "z": 0},
                        {"id": "roof", "x": 1, "y": 1, "z": 40},
                    ],
                    "landingStopId": "lobby",
                }
            ]
        }
    )

    id: str = Field(min_length=1, max_length=128)
    name: Annotated[
        str, StringConstraints(strip_whitespace=True, min_length=1, max_length=100)
    ] = "Elevator"
    # Work in progress may have one stop; World issues lists a car that can't go anywhere.
    stops: list[ElevatorStop] = Field(min_length=1, max_length=MAX_ELEVATOR_STOPS)
    landingStopId: str
    doorOpenSeconds: FiniteFloat = Field(default=5, ge=0, le=300)
    speed: FiniteFloat = Field(default=10, ge=0.1, le=1000)
    soundPlayback: ItemSoundPlayback | None = None
    outsideSoundPlayback: ItemSoundPlayback | None = None
    emitSound: str = Field(default="", max_length=2048)
    emitVolume: StrictInt = Field(default=100, ge=0, le=100)
    emitRange: StrictInt = Field(default=15, ge=1, le=20)
    outsideEmitSound: str = Field(default="", max_length=2048)
    outsideEmitVolume: StrictInt = Field(default=100, ge=0, le=100)
    outsideEmitRange: StrictInt = Field(default=15, ge=1, le=20)
    outsideEmitSoundSpeed: FiniteFloat = Field(default=50, ge=0, le=100)
    outsideEmitSoundTempo: FiniteFloat = Field(default=50, ge=0, le=100)
    outsideEmitInitialDelay: FiniteFloat = Field(default=0, ge=0, le=300)
    outsideEmitLoopDelay: FiniteFloat = Field(default=0, ge=0, le=300)
    outsideEmitEffects: list[EffectStage] = Field(default_factory=list, max_length=12)
    outsideDirectional: bool = False
    outsideFacing: FiniteFloat = Field(default=0, ge=0, le=360)
    emitSoundSpeed: FiniteFloat = Field(default=50, ge=0, le=100)
    emitSoundTempo: FiniteFloat = Field(default=50, ge=0, le=100)
    emitInitialDelay: FiniteFloat = Field(default=0, ge=0, le=300)
    emitLoopDelay: FiniteFloat = Field(default=0, ge=0, le=300)
    emitEffects: list[EffectStage] = Field(default_factory=list, max_length=12)
    directional: bool = False
    facing: FiniteFloat = Field(default=0, ge=0, le=360)
    live: ElevatorLive | None = None
    listEntry: Action | None = None

    @model_validator(mode="after")
    def _stops_are_distinct(self) -> "Elevator":
        if len({stop.id for stop in self.stops}) != len(self.stops):
            raise ValueError("Elevator stops need distinct ids.")
        if self.landingStopId not in {stop.id for stop in self.stops}:
            raise ValueError("The elevator's landing must be one of its stops.")
        return self

    @property
    def served(self) -> list[ElevatorStop]:
        """Stops riders can call the car to or choose; bypassed ones are waypoints."""
        return [stop for stop in self.stops if not stop.bypass]

    @property
    def shared_squares(self) -> list[tuple[int, int, int]]:
        """Squares holding more than one stop: work in progress, out of service."""
        places = [(s.x, s.y, s.z) for s in self.stops]
        return sorted({p for p in places if places.count(p) > 1})

    def served_at(self, x: int, y: int, z: int) -> ElevatorStop | None:
        """The served stop on this square, the one place riders call or board."""
        return next((s for s in self.served if (s.x, s.y, s.z) == (x, y, z)), None)

    def stop(self, stop_id: str | None) -> ElevatorStop | None:
        """Return one stop by id."""
        return next((stop for stop in self.stops if stop.id == stop_id), None)

    @property
    def landing(self) -> ElevatorStop:
        """The stop where the car last parked."""
        stop = self.stop(self.landingStopId)
        assert stop is not None  # nosec B101 - enforced by validation
        return stop


class Incline(BaseModel):
    """Straight walkable slope joining two platforms in one cardinal direction.

    Builders specify a starting endpoint and a signed change in height. Walking
    uses the physical lower and upper endpoints regardless of authoring direction.
    Progress `d` counts steps from the lower endpoint (`0`) to the
    upper endpoint (`travelSteps`). Each step has an authored horizontal length and height change. Coordinates derive from `d` in integer
    tenths, so walking back and forth never accumulates rounding.
    """

    id: str = Field(min_length=1, max_length=128)
    name: Annotated[
        str, StringConstraints(strip_whitespace=True, min_length=1, max_length=100)
    ]
    startX: WorldCoordinate
    startY: WorldCoordinate
    startZ: WorldCoordinate
    direction: CardinalDirection
    length: StrictInt = Field(ge=1, le=1000)
    stepLengthTenths: StrictInt = Field(default=10, ge=0, le=100)
    entryEnds: Literal["both", "start", "end", "none"] = "both"
    heightChangeTenths: StrictInt = Field(ge=-1000, le=1000)
    travelTimeMs: TravelTimeMs = DEFAULT_TRAVEL_TIME_MS
    listEntry: Action | None = None

    @model_validator(mode="before")
    @classmethod
    def normalize_vertical_length(cls, values: object) -> object:
        """Load the earlier single-step vertical geometry into explicit step fields."""
        if (
            isinstance(values, dict)
            and type(values.get("length")) is int
            and values["length"] == 0
        ):
            values = {**values, "length": 1, "stepLengthTenths": 0}
        return values

    def geometry(self) -> tuple[int, int, int, str, int, int, int]:
        """Identify the path independently of its display name or traversal time."""
        return (
            self.startX,
            self.startY,
            self.startZ,
            self.direction,
            self.length,
            self.stepLengthTenths,
            self.heightChangeTenths,
        )

    @field_validator("heightChangeTenths")
    @classmethod
    def require_height_change(cls, value: int) -> int:
        """Require an incline to gain or lose elevation."""
        if value == 0:
            raise ValueError("Height change per step cannot be zero.")
        return value

    @property
    def endXTenths(self) -> int:
        """Return the authored end X in exact tenths."""
        return (
            10 * self.startX
            + CARDINAL_VECTORS[self.direction][0] * self.length * self.stepLengthTenths
        )

    @property
    def endYTenths(self) -> int:
        """Return the authored end Y in exact tenths."""
        return (
            10 * self.startY
            + CARDINAL_VECTORS[self.direction][1] * self.length * self.stepLengthTenths
        )

    @property
    def endX(self) -> int:
        """Return the end point's x coordinate in authoring order."""
        return self.endXTenths // 10

    @property
    def endY(self) -> int:
        """Return the end point's y coordinate in authoring order."""
        return self.endYTenths // 10

    @property
    def end_tenths(self) -> int:
        """Return the exact elevation of the end point in authoring order."""
        return 10 * self.startZ + self.travelSteps * self.heightChangeTenths

    @property
    def travelSteps(self) -> int:
        """Return the number of climb steps, including a vertical segment."""
        return self.length

    @property
    def endZ(self) -> int | None:
        """Return the end point's whole elevation if it has one."""
        return self.end_tenths // 10 if self.end_tenths % 10 == 0 else None

    @property
    def lowerX(self) -> int:
        """Return the lower endpoint's x coordinate."""
        return self.startX if self.heightChangeTenths > 0 else self.endX

    @property
    def lowerY(self) -> int:
        """Return the lower endpoint's y coordinate."""
        return self.startY if self.heightChangeTenths > 0 else self.endY

    @property
    def lowerZ(self) -> int:
        """Return the lower endpoint's integer world elevation."""
        return self.z_at(0)

    @property
    def vector(self) -> tuple[int, int]:
        """Return the uphill unit step."""
        if self.stepLengthTenths == 0:
            return (0, 0)
        return self.entry_vector

    @property
    def entry_vector(self) -> tuple[int, int]:
        """Return the facing that selects the uphill entrance."""
        dx, dy = CARDINAL_VECTORS[self.direction]
        return (dx, dy) if self.heightChangeTenths > 0 else (-dx, -dy)

    @property
    def upperX(self) -> int:
        """Return the upper endpoint's x coordinate."""
        return self.endX if self.heightChangeTenths > 0 else self.startX

    @property
    def upperY(self) -> int:
        """Return the upper endpoint's y coordinate."""
        return self.endY if self.heightChangeTenths > 0 else self.startY

    def tenths_at(self, progress: int) -> int:
        """Return the exact elevation in tenths after `progress` squares."""
        rise = abs(self.heightChangeTenths)
        lower_tenths = min(10 * self.startZ, self.end_tenths)
        return lower_tenths + progress * rise

    def z_at(self, progress: int) -> int:
        """Return the integer world elevation (floored) after `progress` squares."""
        return self.tenths_at(progress) // 10

    @property
    def upperZ(self) -> int | None:
        """Return the upper endpoint elevation, or None when it is fractional."""
        return self.endZ if self.heightChangeTenths > 0 else self.startZ

    def horizontal_tenths_at(self, progress: int) -> tuple[int, int]:
        """Return exact horizontal coordinates at one climb step."""
        dx, dy = self.entry_vector
        lower_x = 10 * self.startX if self.heightChangeTenths > 0 else self.endXTenths
        lower_y = 10 * self.startY if self.heightChangeTenths > 0 else self.endYTenths
        return (
            lower_x + dx * progress * self.stepLengthTenths,
            lower_y + dy * progress * self.stepLengthTenths,
        )

    def xy_at(self, progress: int) -> tuple[int, int]:
        """Return the integer occupied square for one exact climb step."""
        x, y = self.horizontal_tenths_at(progress)
        return x // 10, y // 10

    def progress_at(self, x: int, y: int, z: int | None = None) -> int | None:
        """Find a matching step, using elevation to disambiguate horizontal cells."""
        if (x, y, z) == (self.upperX, self.upperY, self.upperZ):
            return self.travelSteps
        for progress in range(self.travelSteps + 1):
            if self.xy_at(progress) == (x, y) and (
                z is None or self.z_at(progress) == z
            ):
                return progress
        return None

    def is_whole_step(self, progress: int) -> bool:
        """Return whether this step coincides with a whole platform square."""
        x, y = self.horizontal_tenths_at(progress)
        return x % 10 == 0 and y % 10 == 0 and self.tenths_at(progress) % 10 == 0

    def landing_boundaries(self) -> list[tuple[int, int, int, int, int]]:
        """Return each landing's unit wall edge directed into the incline."""
        dx, dy = self.vector
        if (dx, dy) == (0, 0):
            return []
        return [
            (x, y, x + edge_dx, y + edge_dy, self.z_at(progress))
            for progress, edge_dx, edge_dy in (
                (0, dx, dy),
                (self.travelSteps, -dx, -dy),
            )
            if self.is_whole_step(progress)
            for x, y in [self.xy_at(progress)]
        ]

    def plane_crossings(self, origin: int, target: int) -> list[WallMove]:
        """Return the unit wall crossings between two exact climb steps, in travel order.

        Each half-cell plane between the steps' horizontal positions is one
        crossing `(x, y, next_x, next_y, z)` at the elevation interpolated where
        the path meets it. A position exactly on a plane is on its positive side, so
        each traversal meets a plane once in either direction.
        """
        (start_x, start_y), (end_x, end_y) = (
            self.horizontal_tenths_at(origin),
            self.horizontal_tenths_at(target),
        )
        start_z, end_z = self.tenths_at(origin), self.tenths_at(target)
        along_x = start_x != end_x
        start, end = (start_x, end_x) if along_x else (start_y, end_y)
        if start == end:
            return []
        step = 1 if end > start else -1
        cells = range(wall_cell(start / 10), wall_cell(end / 10), step)
        crossings = []
        for cell in cells:
            plane = 10 * cell + 5 * step
            z = crossing_elevation(start, end, start_z, end_z, plane)
            if along_x:
                crossings.append((cell, start_y // 10, cell + step, start_y // 10, z))
            else:
                crossings.append((start_x // 10, cell, start_x // 10, cell + step, z))
        return crossings

    def allows_entry_at(self, progress: int) -> bool:
        """Allow boarding at the configured authored ends, or along an unrestricted flight."""
        if self.entryEnds == "both":
            return True
        if self.entryEnds == "none":
            return False
        from_lower = (self.entryEnds == "start") == (self.heightChangeTenths > 0)
        return progress == (0 if from_lower else self.travelSteps)

    def entries(self) -> tuple[tuple[int, int, int, int, int], ...]:
        """Return (x, y, z, dx, dy) for enabled endpoint entrances."""
        dx, dy = self.entry_vector
        entries = []
        if self.is_whole_step(0) and self.allows_entry_at(0):
            entries.append((self.lowerX, self.lowerY, self.lowerZ, dx, dy))
        if self.upperZ is not None and self.allows_entry_at(self.travelSteps):
            entries.append((self.upperX, self.upperY, self.upperZ, -dx, -dy))
        return tuple(entries)


class AmbianceType(BaseModel):
    """One server-discovered ambiance sound available to world editors."""

    id: str = Field(min_length=1, max_length=128)
    title: str = Field(min_length=1, max_length=100)
    url: str = Field(min_length=1)


class ElevatorTarget(BaseModel):
    """An elevator the receiving player can use from where they stand."""

    elevatorId: str
    label: str
    secondaryLabel: str


class ElevatorUsePacket(BasePacket):
    """Call, enter, open or leave a car; secondary asks for its status."""

    type: Literal["elevator_use"]
    elevatorId: str = Field(max_length=128)
    secondary: bool = False


class ElevatorSelectStopPacket(BasePacket):
    """Request one of the car's stops from inside it."""

    type: Literal["elevator_select_stop"]
    elevatorId: str = Field(max_length=128)
    stopId: str = Field(max_length=64)


class ElevatorResultPacket(BasePacket):
    """Answer one elevator use, stop choice or status request."""

    type: Literal["elevator_result"] = "elevator_result"
    ok: bool
    message: str
    elevatorId: str | None = None


class ElevatorPassengerPacket(BasePacket):
    """One passenger crossing announced only to cabin and landing listeners."""

    type: Literal["elevator_passenger"] = "elevator_passenger"
    elevatorId: str
    playerId: str
    event: Literal["entered", "left"]
    message: str


class ElevatorPositionPacket(BasePacket):
    """Publish a moving cabin's square without changing its saved landing."""

    type: Literal["elevator_position"] = "elevator_position"
    elevatorId: str
    x: int
    y: int
    z: int


class ElevatorStatusPacket(BasePacket):
    """Occupancy and travel state sent to one rider."""

    type: Literal["elevator_status"] = "elevator_status"
    elevatorId: str
    # "choose" asks the rider's web app to reopen the floor list.
    event: Literal["entered", "moving", "arrived", "exited", "choose"]
    z: int
    message: str | None = None
