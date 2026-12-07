"""Spaces packet and data contracts."""

from __future__ import annotations

from typing import Annotated, Literal
from pydantic import (
    BaseModel,
    Field,
    FiniteFloat,
    StrictInt,
    StringConstraints,
    field_validator,
    model_validator,
)
from .audio import EffectStage
from .common import (
    Action,
    BuilderProjection,
    CARDINAL_VECTORS,
    CardinalDirection,
    DEFAULT_TRAVELATOR_SECONDS_PER_SQUARE,
    DEFAULT_TRAVEL_TIME_MS,
    TravelTimeMs,
    TravelatorSecondsPerSquare,
    WorldCoordinate,
)


class WallDoor(BaseModel):
    """Client-safe authored properties and current state of one doorway."""

    id: str
    offset: StrictInt = Field(ge=0)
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
    sortKey: str | None = None
    listEntry: Action | None = None

    def contains(self, x: int, y: int, z: int) -> bool:
        """Return whether the cell lies on this platform, including its edges."""
        return (
            self.z == z
            and self.startX <= x <= self.endX
            and self.startY <= y <= self.endY
        )


class WallStructure(BaseModel):
    """One editable wall run stored separately from world items."""

    id: str
    floorZ: int
    startX: int
    startY: int
    orientation: Literal["horizontal", "vertical"]
    length: int = Field(ge=1)
    title: str = Field(default="Wall", min_length=1, max_length=80)
    movementBlocked: bool = True
    soundTransmission: float = Field(default=0.0, ge=0.0, le=1.0)
    occlusionLowpassHz: int = Field(default=800, ge=20, le=20_000)
    height: int = Field(default=40, ge=0)
    preset: str = Field(default="solid", min_length=1, max_length=40)
    contactSound: str = "/sounds/wall.ogg"
    doors: list[WallDoor] = Field(default_factory=list)
    sortKey: str | None = None
    listEntry: Action | None = None
    doorActions: list[Action] | None = None


class AmbianceRegion(BaseModel):
    """Server-owned inclusive rectangle carrying one looping sound source."""

    id: str = Field(min_length=1, max_length=128)
    name: str = Field(min_length=1, max_length=100)
    soundId: str = Field(min_length=1, max_length=128)
    floorZ: WorldCoordinate
    startX: WorldCoordinate
    startY: WorldCoordinate
    endX: WorldCoordinate
    endY: WorldCoordinate
    volume: StrictInt = Field(default=25, ge=0, le=100)
    fadeDistance: FiniteFloat = Field(default=5.0, ge=0.0, le=100.0)
    effects: list[EffectStage] = Field(default_factory=list, max_length=12)
    sortKey: str | None = None
    listEntry: Action | None = None


class NamedRegion(BaseModel):
    """Server-owned inclusive rectangle describing a named place."""

    id: str = Field(min_length=1, max_length=128)
    name: str = Field(min_length=1, max_length=100)
    floorZ: WorldCoordinate
    startX: WorldCoordinate
    startY: WorldCoordinate
    endX: WorldCoordinate
    endY: WorldCoordinate
    editor: BuilderProjection | None = None
    effects: list[EffectStage] = Field(default_factory=list, max_length=12)
    environmentPriority: StrictInt = Field(default=0, ge=-1000, le=1000)
    sortKey: str | None = None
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
    sortKey: str | None = None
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
    sortKey: str | None = None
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
