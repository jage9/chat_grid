"""Authoritative walkable inclines: validation, durable state and rider lookup."""

from __future__ import annotations

from collections.abc import Iterable
from dataclasses import dataclass
import json
from pathlib import Path
from typing import Literal, Mapping
import uuid

from pydantic import ValidationError

from .client import ClientConnection
from .protocol_models.common import CARDINAL_VECTORS, COORDINATE_LIMIT
from .protocol_models.spaces import Incline, WallMove, wall_cell
from .platform_service import PlatformService
from .structure_service import own_floor_edges
from .state_files import read_state_text, set_aside_unreadable, write_json_atomic
from .movement import COMPASS_STEPS

MAX_INCLINES = 1000


class InclineError(ValueError):
    """Describe rejected incline geometry or a missing authored incline."""


class NoInclineInDirection(InclineError):
    """Indicate that no incline is available in a requested direction."""


@dataclass(frozen=True)
class Place:
    """Where a person stands: their square and, on an incline, which one.

    A shallow ramp's squares share integer x, y and z with the floor beneath
    them, so people share a place only when their incline membership matches
    too. Compare people with places, never with bare coordinates.
    """

    x: float
    y: float
    z: int
    incline_id: str | None
    tenths: int

    @classmethod
    def square(cls, x: int, y: int, z: int) -> Place:
        """Return the place of a floor square."""
        return cls(x, y, z, None, 10 * z)

    @property
    def level(self) -> tuple[int, str | None]:
        """Return the elevation and incline, which together say who is alongside."""
        return (self.z, self.incline_id)


@dataclass(frozen=True)
class InclineEntrance:
    """One end of an incline that a traveler standing there can walk onto."""

    incline: Incline
    end: Literal["lower", "upper"]

    @property
    def step(self) -> tuple[int, int]:
        """Return the walking step that enters the incline from this end."""
        dx, dy = self.incline.vector
        return (dx, dy) if self.end == "lower" else (-dx, -dy)

    @property
    def facing_step(self) -> tuple[int, int]:
        """Return the facing that selects this entrance among shared climbs."""
        dx, dy = self.incline.entry_vector
        return (dx, dy) if self.end == "lower" else (-dx, -dy)

    @property
    def enabled(self) -> bool:
        """Return whether this authored endpoint accepts new riders."""
        progress = 0 if self.end == "lower" else self.incline.travelSteps
        return self.incline.allows_entry_at(progress)

    @property
    def label(self) -> str:
        """Describe the entrance as "<name>, up <uphill>" or "<name>, down <downhill>"."""
        climb = "up" if self.end == "lower" else "down"
        direction = next(
            name
            for name, vector in CARDINAL_VECTORS.items()
            if vector == self.facing_step
        )
        if self.incline.stepLengthTenths == 0:
            return f"{self.incline.name}, {climb}, face {direction}"
        return f"{self.incline.name}, {climb} {direction}"


@dataclass(frozen=True)
class InclineStep:
    """One valid climb step, with progress measured from the lower endpoint."""

    incline: Incline
    origin: int
    target: int


class InclineService:
    """Own straight inclines and resolve standing support at their endpoints."""

    def __init__(self, *, state_file: Path | None, geometry: PlatformService) -> None:
        """Load inclines against the active standing-platform geometry."""
        self.state_file = state_file
        self.geometry = geometry
        self.inclines: dict[str, Incline] = {}
        # Entrances keyed by endpoint square, so per-step lookups never scan.
        self._entrances: dict[tuple[int, int, int], list[InclineEntrance]] = {}
        if state_file is not None:
            try:
                raw = read_state_text(state_file)
                if raw is not None:
                    self.restore_state(json.loads(raw))
            except Exception as exc:
                if not set_aside_unreadable(state_file, exc):
                    self.state_file = None

    def add(self, values: Mapping[str, object]) -> Incline:
        """Create one validated incline."""
        if len(self.inclines) >= MAX_INCLINES:
            raise InclineError("The world has reached its incline limit.")
        incline = self._candidate({**values, "id": str(uuid.uuid4())})
        self.inclines[incline.id] = incline
        self._index()
        return incline

    def update(self, incline_id: str, values: Mapping[str, object]) -> Incline:
        """Validate the complete replacement before applying partial edits."""
        current = self._get(incline_id)
        if not values:
            raise InclineError("No incline property was supplied.")
        incline = self._candidate({**current.model_dump(), **values, "id": current.id})
        self.inclines[incline.id] = incline
        self._index()
        return incline

    def remove(self, incline_id: str) -> Incline:
        """Remove and return a complete authored incline."""
        incline = self._get(incline_id)
        del self.inclines[incline_id]
        self._index()
        return incline

    def dump_state(self) -> list[dict]:
        """Use one canonical representation for live saves and checkpoints."""
        return [
            incline.model_dump(mode="json", exclude={"listEntry"})
            for incline in self.inclines.values()
        ]

    def restore_state(self, raw: object) -> None:
        """Validate a whole dataset before replacing the live inclines."""
        if not isinstance(raw, list) or len(raw) > MAX_INCLINES:
            raise InclineError("Incline state must be a list within the world limit.")
        loaded: dict[str, Incline] = {}
        for entry in raw:
            incline = Incline.model_validate(entry)
            if incline.id in loaded:
                raise InclineError("Duplicate incline id.")
            self.validate(incline, others=loaded)
            loaded[incline.id] = incline
        self.inclines = loaded
        self._index()

    def _index(self) -> None:
        entrances: dict[tuple[int, int, int], list[InclineEntrance]] = {}
        for incline in sorted(
            self.inclines.values(), key=lambda value: (value.name.casefold(), value.id)
        ):
            upper_z = incline.upperZ
            if incline.is_whole_step(0):
                entrances.setdefault(
                    (incline.lowerX, incline.lowerY, incline.lowerZ), []
                ).append(InclineEntrance(incline, "lower"))
            if upper_z is not None:
                entrances.setdefault(
                    (incline.upperX, incline.upperY, upper_z), []
                ).append(InclineEntrance(incline, "upper"))
        self._entrances = entrances

    def save_state(self) -> None:
        """Atomically persist the same representation captured by checkpoints."""
        if self.state_file is not None:
            write_json_atomic(self.state_file, self.dump_state())

    def unsupported_endpoints(
        self, incline: Incline
    ) -> list[tuple[Literal["start", "end"], tuple[int, int, int | float]]]:
        """Report missing platform support in the saved incline's authoring order."""
        endpoints: list[
            tuple[Literal["start", "end"], tuple[int, int, int | float]]
        ] = [
            ("start", (incline.startX, incline.startY, incline.startZ)),
            (
                "end",
                (
                    incline.endX,
                    incline.endY,
                    incline.endZ
                    if incline.endZ is not None
                    else incline.end_tenths / 10,
                ),
            ),
        ]
        return [
            (label, point)
            for label, point in endpoints
            if isinstance(point[2], float)
            or not self.geometry.contains(point[0], point[1], point[2])
        ]

    def validate(
        self, incline: Incline, *, others: Mapping[str, Incline] | None = None
    ) -> None:
        """Require whole horizontal endpoints, bounded coordinates and unique entries."""
        if incline.endXTenths % 10 or incline.endYTenths % 10:
            raise InclineError("The end point must reach a whole square.")
        if (
            max(abs(incline.endX), abs(incline.endY), abs(incline.end_tenths) / 10)
            > COORDINATE_LIMIT
        ):
            raise InclineError("Keep the end point within the coordinate range.")
        entries = set(incline.entries())
        for other in (self.inclines if others is None else others).values():
            if other.id != incline.id and entries.intersection(other.entries()):
                raise InclineError(
                    f"{other.name} already starts at that endpoint in the same direction."
                )

    def position(self, client: ClientConnection) -> tuple[Incline, int] | None:
        """Return a rider's place on a flight, including its unfinished endpoints."""
        incline = self.inclines.get(client.incline_id or "")
        if incline is None or client.elevator_id is not None:
            return None
        progress = client.incline_progress
        if progress is None:
            progress = incline.progress_at(client.x, client.y, client.z)
        if (
            progress is None
            or not 0 <= progress <= incline.travelSteps
            or incline.xy_at(progress) != (client.x, client.y)
            or client.z != incline.z_at(progress)
        ):
            return None
        return incline, progress

    def place(self, client: ClientConnection) -> Place:
        """Return where a person stands, including the incline they are on."""
        riding = self.position(client)
        if riding is None:
            return Place.square(client.x, client.y, client.z)
        incline, progress = riding
        x, y = incline.horizontal_tenths_at(progress)
        return Place(x / 10, y / 10, client.z, incline.id, incline.tenths_at(progress))

    def spatial_position(self, client: ClientConnection) -> tuple[float, float, float]:
        """Return world geometry coordinates, including fractions on a climb step."""
        if client.incline_id is None:
            return client.x, client.y, client.z
        position = self.place(client)
        if position.incline_id is None:
            return client.x, client.y, client.z
        return position.x, position.y, position.tenths / 10

    def endpoint_edges(self, client: ClientConnection) -> list[WallMove]:
        """Return reachable edges directed from the player's side of each wall.

        Only whole steps can reach adjacent platform exits. At a landing
        doorway the rider's approach side follows the same half-cell plane
        as the climb, even while the published position rounds down.
        """
        riding = self.position(client)
        if riding:
            flight, progress = riding
            tx, ty = flight.horizontal_tenths_at(progress)
            here = (wall_cell(tx / 10), wall_cell(ty / 10))
            edges: list[WallMove] = []
            if flight.is_whole_step(progress):
                edges.extend(
                    edge
                    for edge in own_floor_edges(client)
                    if self.geometry.contains(edge[2], edge[3], client.z)
                )
            flights = [flight]
        else:
            edges = own_floor_edges(client)
            if client.elevator_id is not None:
                return edges
            here = (client.x, client.y)
            flights = [
                entry.incline
                for entry in self._entrances.get((client.x, client.y, client.z), ())
            ]
        for flight in flights:
            for x, y, nx, ny, z in flight.landing_boundaries():
                if here == (x, y):
                    edges.append((x, y, nx, ny, z))
                elif here == (nx, ny):
                    edges.append((nx, ny, x, y, z))
        return list(dict.fromkeys(edges))

    def nearest_endpoint(self, client: ClientConnection) -> tuple[int, int, int] | None:
        """Return the closest supported landing for a rider, if any."""
        riding = self.position(client)
        if riding is None:
            return None
        incline, progress = riding
        endpoints = sorted(
            (0, incline.travelSteps), key=lambda step: abs(step - progress)
        )
        for step in endpoints:
            x, y = incline.xy_at(step)
            z = incline.z_at(step)
            if incline.is_whole_step(step) and self.geometry.contains(x, y, z):
                return (x, y, z)
        return None

    def recovery_landing(self, client: ClientConnection) -> tuple[int, int, int] | None:
        """Recover a rider to a supported whole endpoint or the grid start."""
        if self.position(client) is None:
            return None
        return self.nearest_endpoint(client) or self.geometry.spawn()

    def riders(
        self, incline_id: str, clients: Iterable[ClientConnection]
    ) -> list[ClientConnection]:
        """Return the given clients currently standing on this incline."""
        return [
            client
            for client in clients
            if (riding := self.position(client)) is not None
            and riding[0].id == incline_id
        ]

    def entrances_at(
        self, x: int, y: int, z: int, *, include_closed: bool = False
    ) -> list[InclineEntrance]:
        """Return the authored incline ends at a square, ordered by name."""
        return [
            entry
            for entry in self._entrances.get((x, y, z), ())
            if include_closed or entry.enabled
        ]

    def climb_plan(
        self, client: ClientConnection, direction: Literal["up", "down"]
    ) -> InclineStep:
        """Resolve the requested vertical direction to one complete climb step."""
        riding = self.position(client)
        if riding is not None:
            incline, progress = riding
            step = 1 if direction == "up" else -1
            if incline.entryEnds != "none" and not incline.allows_entry_at(
                0 if step > 0 else incline.travelSteps
            ):
                allowed = "down" if step > 0 else "up"
                raise InclineError(f"{incline.name} only goes {allowed}.")
            if not 0 <= progress + step <= incline.travelSteps:
                raise InclineError(
                    f"{incline.name} has no landing platform in that direction."
                )
            return InclineStep(incline, progress, progress + step)
        end = "lower" if direction == "up" else "upper"
        entrances = [
            entrance
            for entrance in self.entrances_at(client.x, client.y, client.z)
            if entrance.end == end
        ]
        if not entrances:
            closed = [
                entrance
                for entrance in self._entrances.get((client.x, client.y, client.z), ())
                if entrance.end == end
            ]
            if closed:
                names = ", ".join(entrance.incline.name for entrance in closed)
                raise InclineError(f"{names} is closed to entry from this end.")
            raise NoInclineInDirection(f"No incline goes {direction} from here.")
        if len(entrances) > 1:
            facing = COMPASS_STEPS[client.facing_deg // 45]
            selected = [
                entrance for entrance in entrances if entrance.facing_step == facing
            ]
            if len(selected) != 1:
                choices = "; ".join(entrance.label for entrance in entrances)
                raise InclineError(
                    f"More than one incline goes {direction} from here. {choices}. "
                    "Use Q or E to face the incline, then press Page Up or Page Down."
                )
            entrances = selected
        entrance = entrances[0]
        if not self.geometry.contains(client.x, client.y, client.z):
            raise InclineError(
                f"{entrance.incline.name} has no landing platform in that direction."
            )
        incline = entrance.incline
        origin = 0 if entrance.end == "lower" else incline.travelSteps
        return InclineStep(incline, origin, origin + (1 if direction == "up" else -1))

    def _get(self, incline_id: str) -> Incline:
        incline = self.inclines.get(incline_id)
        if incline is None:
            raise InclineError("Incline not found.")
        return incline

    def _candidate(self, values: Mapping[str, object]) -> Incline:
        try:
            incline = Incline.model_validate(values)
        except ValidationError as exc:
            raise InclineError(str(exc.errors()[0]["msg"])) from exc
        self.validate(incline)
        return incline
