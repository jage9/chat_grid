"""Server-authoritative wall geometry, validation, and persistence.

A wall run occupies horizontal unit edges and spans an inclusive range of
elevations. The edge index keeps, for each unit edge, the disjoint elevation
spans of the walls standing on it, so a crossing at any exact elevation finds
its wall without expanding a tall wall into one entry per floor.
"""

from __future__ import annotations

from bisect import bisect_right, insort
from collections.abc import Callable, Iterator, Mapping
import json
import logging
from pathlib import Path
from typing import Literal, NamedTuple, cast
import uuid

from .client import ClientConnection
from .protocol_models.spaces import (
    Incline,
    WallMove,
    WallStructure,
    WallDoor,
    migrate_saved_wall,
)
from .platform_service import PlatformService
from .state_files import read_state_text, set_aside_unreadable, write_json_atomic

LOGGER = logging.getLogger("chgrid.server.structures")

# (orientation, x, y) of one unit wall edge.
Edge = tuple[str, int, int]
# (startZ, endZ, wall id) of one wall's span on an edge.
Span = tuple[int, int, str]
# A wall met by a crossing, and the door it passes through at that elevation.
Crossing = tuple[WallStructure, WallDoor | None]


class WallCorner(NamedTuple):
    """Barriers beside the starting and ending cells of a diagonal crossing."""

    vertical: WallStructure | None
    horizontal: WallStructure | None
    far_vertical: WallStructure | None
    far_horizontal: WallStructure | None

    def blocker(self) -> WallStructure | None:
        """A corner is closed only when both orders of crossing the axes are blocked."""
        x_first = self.vertical or self.far_horizontal
        y_first = self.horizontal or self.far_vertical
        return x_first if y_first else None


def own_floor_edges(client: ClientConnection) -> list[WallMove]:
    """Return the four directed edges leaving a square on its own floor."""
    return [
        (client.x, client.y, client.x + dx, client.y + dy, client.z)
        for dx, dy in ((0, 1), (1, 0), (0, -1), (-1, 0))
    ]


class StructureError(ValueError):
    """Describe a rejected World Builder structure mutation."""


class StructureService:
    """Own wall runs and their unit-edge, elevation-span collision index."""

    def __init__(
        self,
        *,
        state_file: Path | None,
        grid_size: int,
        presets: Mapping[str, Mapping[str, object]],
        geometry: PlatformService | None = None,
        reachable_edges: Callable[[ClientConnection], list[WallMove]] = own_floor_edges,
    ) -> None:
        """Load structures and normalize editable server preset definitions.

        `reachable_edges` supplies directed crossings for door offers and use.
        Its origin can differ from the published movement cell on an incline.
        """

        self.state_file = state_file
        self.reachable_edges = reachable_edges
        self.grid_size = max(1, int(grid_size))
        self.geometry = geometry
        self.presets = {str(key): dict(value) for key, value in presets.items()}
        self.structures: dict[str, WallStructure] = {}
        self._edges: dict[Edge, list[Span]] = {}
        self.door_pins: dict[str, str] = {}
        self.load_state()

    @property
    def has_wall_edges(self) -> bool:
        """Return whether the canonical index contains any wall geometry."""
        return bool(self._edges)

    def preset_snapshot(self) -> list[dict[str, object]]:
        """Return deterministic client-safe World Builder preset definitions."""

        return [
            {"id": preset_id, **values}
            for preset_id, values in sorted(self.presets.items())
        ]

    @staticmethod
    def wall_edges(wall: WallStructure) -> list[Edge]:
        """Expand one editable run into canonical unit-edge keys."""

        return [
            (wall.orientation, *wall.edge_position(offset))
            for offset in range(wall.length)
        ]

    def add_wall(
        self, client: ClientConnection, *, preset_id: str, direction: str
    ) -> WallStructure:
        """Create a one-edge wall beside the requesting builder."""

        preset = self.presets.get(preset_id)
        if preset is None:
            raise StructureError("Unknown wall preset.")
        placement = {
            "north": (client.x, client.y + 1, "horizontal"),
            "south": (client.x, client.y, "horizontal"),
            "east": (client.x + 1, client.y, "vertical"),
            "west": (client.x, client.y, "vertical"),
        }.get(direction)
        if placement is None:
            raise StructureError("Unknown wall direction.")
        start_x, start_y, orientation = placement
        wall = WallStructure(
            id=str(uuid.uuid4()),
            startZ=client.z,
            endZ=client.z,
            startX=start_x,
            startY=start_y,
            orientation=cast(Literal["horizontal", "vertical"], orientation),
            length=1,
            title=str(preset.get("title", "Wall")),
            movementBlocked=bool(preset.get("movementBlocked", True)),
            soundTransmission=self._preset_number(preset, "soundTransmission", 0.0),
            occlusionLowpassHz=int(
                self._preset_number(preset, "occlusionLowpassHz", 800)
            ),
            preset=preset_id,
            contactSound=str(preset.get("contactSound", "/sounds/wall.ogg")),
        )
        self._validate_wall(wall)
        self._insert(wall)
        return wall

    def resize_wall(
        self, structure_id: str, *, endpoint: str, delta: int
    ) -> WallStructure:
        """Move one wall endpoint by one edge and return the updated wall."""

        if delta not in {-1, 1}:
            raise StructureError("Wall resize delta must be -1 or 1.")
        wall = self.structures.get(structure_id)
        if wall is None:
            raise StructureError("Wall not found.")
        start = wall.startX if wall.orientation == "horizontal" else wall.startY
        coordinate = start if endpoint == "start" else start + wall.length - 1
        return self.set_wall_endpoint(
            structure_id, endpoint=endpoint, coordinate=coordinate + delta
        )

    def set_wall_endpoint(
        self, structure_id: str, *, endpoint: str, coordinate: int
    ) -> WallStructure:
        """Atomically move an endpoint to an absolute edge and retain door positions."""
        wall = self.structures.get(structure_id)
        if wall is None:
            raise StructureError("Wall not found.")
        start = wall.startX if wall.orientation == "horizontal" else wall.startY
        values = wall.model_dump()
        if endpoint == "start":
            delta = coordinate - start
            values["startX" if wall.orientation == "horizontal" else "startY"] = (
                coordinate
            )
            values["length"] -= delta
            for door in values["doors"]:
                door["offset"] -= delta
            if any(door["offset"] < 0 for door in values["doors"]):
                raise StructureError("Remove the door before trimming that wall edge.")
        elif endpoint == "end":
            values["length"] = coordinate - start + 1
        else:
            raise StructureError("Unknown wall endpoint.")
        if values["length"] < 1:
            raise StructureError("A wall must remain at least one square long.")
        return self._replace(wall, WallStructure.model_validate(values))

    @staticmethod
    def wall_edge_anchor(
        wall: WallStructure, endpoint: Literal["start", "end"]
    ) -> tuple[int, int, int]:
        """Return the first or last occupied edge anchor at the wall's base."""
        offset = 0 if endpoint == "start" else wall.length - 1
        return (*wall.edge_position(offset), wall.startZ)

    def slide_wall(self, structure_id: str, *, delta: int) -> WallStructure:
        """Translate a complete wall run by one perpendicular grid edge."""

        wall = self._get(structure_id)
        values = wall.model_dump()
        values["startY" if wall.orientation == "horizontal" else "startX"] += delta
        if delta:
            self._move_doors(values)
        return self._replace(wall, WallStructure.model_validate(values))

    def set_wall_elevation(
        self, structure_id: str, *, edge: Literal["start", "end"], z: int
    ) -> WallStructure:
        """Move the bottom or top of a wall's span, keeping every door inside it."""

        wall = self._get(structure_id)
        start, end = (z, wall.endZ) if edge == "start" else (wall.startZ, z)
        if start > end:
            raise StructureError("A wall's top elevation cannot be below its bottom.")
        values = wall.model_dump()
        values.update(startZ=start, endZ=end)
        return self._replace(wall, WallStructure.model_validate(values))

    def slide_wall_elevation(self, structure_id: str, *, z: int) -> WallStructure:
        """Move a wall's whole span to start at z, carrying its doors with it."""

        wall = self._get(structure_id)
        delta = z - wall.startZ
        values = wall.model_dump()
        values.update(startZ=wall.startZ + delta, endZ=wall.endZ + delta)
        for door in values["doors"]:
            door["z"] += delta
        if delta:
            self._move_doors(values)
        return self._replace(wall, WallStructure.model_validate(values))

    def rotate_wall(
        self, structure_id: str, *, orientation: Literal["horizontal", "vertical"]
    ) -> WallStructure:
        """Rotate a wall around its start coordinate when the new run fits."""

        wall = self._get(structure_id)
        if wall.orientation == orientation:
            return wall
        values = wall.model_dump()
        values["orientation"] = orientation
        self._move_doors(values)
        return self._replace(wall, WallStructure.model_validate(values))

    @staticmethod
    def _move_doors(values: dict) -> None:
        """Refuse door actions confirmed before the doors moved to another edge or floor."""
        for door in values["doors"]:
            door["revision"] += 1

    def _get(self, structure_id: str) -> WallStructure:
        wall = self.structures.get(structure_id)
        if wall is None:
            raise StructureError("Wall not found.")
        return wall

    def _replace(self, wall: WallStructure, updated: WallStructure) -> WallStructure:
        """Atomically swap a validated wall into storage and the edge index."""
        self._validate_wall(updated, exclude_id=wall.id)
        self._remove_from_index(wall)
        self._insert(updated)
        return updated

    def update_wall(
        self,
        structure_id: str,
        *,
        preset_id: str | None,
        sound_transmission: float | None,
        occlusion_lowpass_hz: int | None,
        contact_sound: str | None,
    ) -> WallStructure:
        """Update explicit properties or reapply a preset to one wall run."""

        wall = self.structures.get(structure_id)
        if wall is None:
            raise StructureError("Wall not found.")
        if all(
            value is None
            for value in (
                preset_id,
                sound_transmission,
                occlusion_lowpass_hz,
                contact_sound,
            )
        ):
            raise StructureError("No wall property was supplied.")
        values = wall.model_dump()
        if preset_id is not None:
            preset = self.presets.get(preset_id)
            if preset is None:
                raise StructureError("Unknown wall preset.")
            values.update(
                {
                    "title": str(preset.get("title", "Wall")),
                    "movementBlocked": bool(preset.get("movementBlocked", True)),
                    "soundTransmission": self._preset_number(
                        preset, "soundTransmission", 0.0
                    ),
                    "occlusionLowpassHz": int(
                        self._preset_number(preset, "occlusionLowpassHz", 800)
                    ),
                    "preset": preset_id,
                    "contactSound": str(preset.get("contactSound", "/sounds/wall.ogg")),
                }
            )
        if sound_transmission is not None:
            values["soundTransmission"] = sound_transmission
        if occlusion_lowpass_hz is not None:
            values["occlusionLowpassHz"] = occlusion_lowpass_hz
        if contact_sound is not None:
            values["contactSound"] = contact_sound.strip()
        updated = WallStructure.model_validate(values)
        self.structures[wall.id] = updated
        return updated

    def remove(self, structure_id: str) -> WallStructure:
        """Remove and return one complete wall structure."""

        wall = self.structures.get(structure_id)
        if wall is None:
            raise StructureError("Wall not found.")
        self._remove_from_index(wall)
        del self.structures[structure_id]
        for door in wall.doors:
            self.door_pins.pop(door.id, None)
        return wall

    def corner_walls(
        self, x: int, y: int, next_x: int, next_y: int, z: float, *, movement: bool
    ) -> WallCorner:
        """Meet all four edges at one elevation. Passable materials still affect sound."""
        line_x, line_y = max(x, next_x), max(y, next_y)

        def barrier(orientation: str, edge_x: int, edge_y: int) -> WallStructure | None:
            if not movement:
                return self.acoustic_wall_at(z, orientation, edge_x, edge_y)
            wall = self._wall_at((orientation, edge_x, edge_y), z)
            return wall if wall is not None and wall.movementBlocked else None

        return WallCorner(
            barrier("vertical", line_x, y),
            barrier("horizontal", x, line_y),
            barrier("vertical", line_x, next_y),
            barrier("horizontal", next_x, line_y),
        )

    def blocking_wall_for_move(
        self, *, x: int, y: int, z: float, next_x: int, next_y: int
    ) -> WallStructure | None:
        """Return a blocking wall under the agreed cardinal/diagonal corner rule.

        `z` is the exact elevation of the crossing; only walls whose span
        includes it, and only doors at exactly that elevation, apply.
        """

        dx = next_x - x
        dy = next_y - y
        if abs(dx) > 1 or abs(dy) > 1 or (dx == 0 and dy == 0):
            return None
        if dx and dy:
            return self.corner_walls(x, y, next_x, next_y, z, movement=True).blocker()

        crossed = [
            wall
            for wall in self.walls_crossed_for_move(
                x=x, y=y, z=z, next_x=next_x, next_y=next_y
            )
            if wall.movementBlocked
        ]
        return crossed[0] if crossed else None

    def incline_wall_moves(
        self, incline: Incline, origin: int, target: int
    ) -> list[WallMove]:
        """Check each crossed plane and its landing thresholds in travel order.

        A landing door controls passage through its own wall on that stair.
        Keep any other wall or doorway at the actual crossing height, and
        check both thresholds independently on a one-square flight.
        """
        landings = {
            (x, y, nx, ny): z for x, y, nx, ny, z in incline.landing_boundaries()
        }
        moves: list[WallMove] = []
        for x, y, nx, ny, z in incline.plane_crossings(origin, target):
            leaving = landings.get((x, y, nx, ny))
            arriving = landings.get((nx, ny, x, y))
            if leaving is not None:
                moves.append((x, y, nx, ny, leaving))
            # A cardinal plane meets at most one wall at z. If the same
            # wall has a landing door, the threshold check governs it.
            use_landing = False
            if leaving is not None or arriving is not None:
                for wall, door in self.crossings_for_move(
                    x=x, y=y, z=z, next_x=nx, next_y=ny
                ):
                    use_landing = door is None and any(
                        level is not None and wall.door_at(x, y, level) is not None
                        for level in (leaving, arriving)
                    )
            if not use_landing:
                moves.append((x, y, nx, ny, z))
            if arriving is not None:
                moves.append((x, y, nx, ny, arriving))
        return moves

    def crossings_for_move(
        self, *, x: int, y: int, z: float, next_x: int, next_y: int
    ) -> list[Crossing]:
        """Return each stored wall, and its door at z, on the edges one step crosses."""

        dx = next_x - x
        dy = next_y - y
        if abs(dx) > 1 or abs(dy) > 1 or (dx == 0 and dy == 0):
            return []
        edges: list[Edge] = []
        if dx:
            edges.append(("vertical", x + (1 if dx > 0 else 0), y))
        if dy:
            edges.append(("horizontal", x, y + (1 if dy > 0 else 0)))
        return [
            crossing
            for edge in edges
            if (crossing := self._crossing(edge, z)) is not None
        ]

    def walls_crossed_for_move(
        self, *, x: int, y: int, z: float, next_x: int, next_y: int
    ) -> list[WallStructure]:
        """Return the effective walls, doors applied, met by one adjacent-cell move."""

        return [
            self._effective(wall, door)
            for wall, door in self.crossings_for_move(
                x=x, y=y, z=z, next_x=next_x, next_y=next_y
            )
        ]

    def doors_crossed_for_moves(
        self, moves: list[WallMove]
    ) -> frozenset[tuple[str, str]]:
        """Identify doors at the exact edges and elevations an accepted movement crossed."""
        return frozenset(
            (wall.id, door.id)
            for x, y, next_x, next_y, z in moves
            for wall, door in self.crossings_for_move(
                x=x, y=y, z=z, next_x=next_x, next_y=next_y
            )
            if door is not None
        )

    def dump_state(self) -> list[dict]:
        """Encode walls and private PIN verifiers for durable world storage."""

        payload = []
        for wall in self.structures.values():
            entry = wall.model_dump(
                exclude={
                    "editor": True,
                    "listEntry": True,
                    "doorActions": True,
                    "doors": {"__all__": {"listEntry"}},
                }
            )
            entry["doorPins"] = {
                door.id: self.door_pins[door.id]
                for door in wall.doors
                if door.id in self.door_pins
            }
            payload.append(entry)
        return payload

    def restore_state(self, raw: object) -> None:
        """Validate all walls and lock verifiers before replacing live geometry."""

        if not isinstance(raw, list):
            raise StructureError("Structure state must be a list.")
        staged = StructureService(
            state_file=None,
            grid_size=self.grid_size,
            presets=self.presets,
            geometry=self.geometry,
        )
        for entry in raw:
            wall = WallStructure.model_validate(migrate_saved_wall(entry))
            if wall.id in staged.structures:
                raise StructureError("Duplicate wall id.")
            staged._validate_wall(wall)
            pins = entry.get("doorPins", {})
            if not isinstance(pins, dict):
                raise StructureError("Door PIN state is invalid.")
            for door in wall.doors:
                if door.hasPin:
                    verifier = pins.get(door.id)
                    if not isinstance(verifier, str) or not verifier.startswith(
                        "$argon2"
                    ):
                        raise StructureError("Door PIN verifier is missing.")
                    staged.door_pins[door.id] = verifier
            staged._insert(wall)
        self.structures = staged.structures
        self._edges = staged._edges
        self.door_pins = staged.door_pins

    def save_state(self) -> None:
        """Persist structures independently from world item state."""

        if self.state_file is None:
            return
        try:
            payload = self.dump_state()
            write_json_atomic(self.state_file, payload)
        except Exception as exc:
            LOGGER.warning(
                "failed to persist structures to %s: %s", self.state_file, exc
            )

    def load_state(self) -> None:
        """Load valid, non-overlapping wall runs from persistent storage."""

        if self.state_file is None:
            return
        try:
            text = read_state_text(self.state_file)
            if text is None:
                return
            raw = json.loads(text)
            self.restore_state(raw)
            LOGGER.info(
                "loaded %d structures from %s", len(self.structures), self.state_file
            )
        except Exception as exc:
            self.structures.clear()
            self._edges.clear()
            self.door_pins.clear()
            if not set_aside_unreadable(self.state_file, exc):
                self.state_file = None

    @staticmethod
    def _preset_number(
        preset: Mapping[str, object], key: str, default: int | float
    ) -> int | float:
        """Return one numeric preset value or reject malformed service input."""

        value = preset.get(key, default)
        if not isinstance(value, (int, float)):
            raise StructureError(f"Wall preset {key} must be numeric.")
        return value

    def _validate_wall(
        self, wall: WallStructure, exclude_id: str | None = None
    ) -> None:
        """Validate bounds, door placement and disjoint spans on every edge of a run."""

        if self.geometry is None:
            if wall.orientation == "horizontal":
                in_bounds = (
                    0 <= wall.startX < self.grid_size
                    and 0 <= wall.startY <= self.grid_size
                    and wall.startX + wall.length <= self.grid_size
                )
            else:
                in_bounds = (
                    0 <= wall.startX <= self.grid_size
                    and 0 <= wall.startY < self.grid_size
                    and wall.startY + wall.length <= self.grid_size
                )
        else:
            # A platform footprint on either side, at any elevation, anchors the
            # edge; the wall itself may stand above or below that platform.
            geometry = self.geometry
            in_bounds = all(
                geometry.has_footprint(x, y)
                or geometry.has_footprint(
                    x - (orientation == "vertical"), y - (orientation == "horizontal")
                )
                for orientation, x, y in self.wall_edges(wall)
            )
        if not in_bounds:
            raise StructureError("Wall would extend outside the world.")
        places: set[tuple[int, int]] = set()
        ids: set[str] = set()
        for door in wall.doors:
            if (
                door.offset >= wall.length
                or (door.offset, door.z) in places
                or door.id in ids
            ):
                raise StructureError("Remove the door before trimming that wall edge.")
            if not wall.covers(door.z):
                raise StructureError(
                    "Remove the door before trimming that wall elevation."
                )
            places.add((door.offset, door.z))
            ids.add(door.id)
            if any(
                door.id == other.id
                for existing in self.structures.values()
                if existing.id != exclude_id
                for other in existing.doors
            ):
                raise StructureError("Door identity is already in use.")
            if door.unlockMode == "keypad" and not door.hasPin:
                raise StructureError("A keypad door needs a PIN verifier.")
            if door.isLocked and (not door.hasPin or door.unlockMode != "keypad"):
                raise StructureError("A door needs a keypad PIN before it can lock.")
            if not self._door_supported(wall, door.offset, door.z):
                raise StructureError("A door needs walkable tiles on both sides.")
        for edge in self.wall_edges(wall):
            if any(
                wall_id != exclude_id and start <= wall.endZ and wall.startZ <= end
                for start, end, wall_id in self._edges.get(edge, ())
            ):
                raise StructureError("A wall already occupies part of that edge.")

    def _door_supported(self, wall: WallStructure, offset: int, z: int) -> bool:
        horizontal = wall.orientation == "horizontal"
        if self.geometry is None:
            return 0 < (wall.startY if horizontal else wall.startX) < self.grid_size
        x, y = wall.edge_position(offset)
        return self.geometry.contains(x, y, z) and self.geometry.contains(
            x - (not horizontal), y - horizontal, z
        )

    def door_positions(self, wall: WallStructure) -> Iterator[tuple[int, int]]:
        """Yield free (absolute edge, elevation) places, ordered along the run.

        Intersect the surfaces beside each edge once. Public wall lists need
        only the first free place, while the door chooser needs all of them.
        """
        horizontal = wall.orientation == "horizontal"
        start = wall.startX if horizontal else wall.startY
        occupied = {(door.offset, door.z) for door in wall.doors}
        for offset in range(wall.length):
            if self.geometry is None:
                levels = (
                    {wall.startZ}
                    if self._door_supported(wall, offset, wall.startZ)
                    else set()
                )
            else:
                x, y = wall.edge_position(offset)
                levels = self.geometry.elevations_at(
                    x, y
                ) & self.geometry.elevations_at(x - (not horizontal), y - horizontal)
            for z in sorted(levels):
                if wall.covers(z) and (offset, z) not in occupied:
                    yield start + offset, z

    def _insert(self, wall: WallStructure) -> None:
        """Insert a validated wall's span on each of its unit edges."""

        self.structures[wall.id] = wall
        for edge in self.wall_edges(wall):
            insort(self._edges.setdefault(edge, []), (wall.startZ, wall.endZ, wall.id))

    def _remove_from_index(self, wall: WallStructure) -> None:
        """Remove one wall's spans from the collision index."""

        for edge in self.wall_edges(wall):
            spans = [span for span in self._edges.get(edge, ()) if span[2] != wall.id]
            if spans:
                self._edges[edge] = spans
            else:
                self._edges.pop(edge, None)

    def _crossing(self, edge: Edge, z: float) -> Crossing | None:
        """Resolve a crossing at one exact elevation to its wall and door."""

        spans = self._edges.get(edge)
        if not spans:
            return None
        index = bisect_right(spans, z, key=lambda span: span[0]) - 1
        if index < 0 or z > spans[index][1]:
            return None
        wall = self.structures.get(spans[index][2])
        if wall is None:
            return None
        return wall, wall.door_at(edge[1], edge[2], z)

    @staticmethod
    def _effective(wall: WallStructure, door: WallDoor | None) -> WallStructure:
        """Present a doorway as the wall a crossing actually meets."""
        if door is None:
            return wall
        return wall.model_copy(
            update={
                "movementBlocked": not door.isOpen,
                "contactSound": "",
                "title": door.title,
                "soundTransmission": 1.0 if door.isOpen else wall.soundTransmission,
                "occlusionLowpassHz": 20_000
                if door.isOpen
                else wall.occlusionLowpassHz,
            }
        )

    def _wall_at(self, edge: Edge, z: float) -> WallStructure | None:
        """Resolve a crossing to the effective wall it meets, if any."""
        crossing = self._crossing(edge, z)
        return None if crossing is None else self._effective(*crossing)

    def acoustic_wall_at(
        self, z: float, orientation: str, x: int, y: int
    ) -> WallStructure | None:
        """Resolve a ray crossing at an exact elevation; an open door lets it through."""
        crossing = self._crossing((orientation, x, y), z)
        if crossing is None:
            return None
        wall, door = crossing
        if door is None:
            return wall
        return None if door.isOpen else wall

    def validate_doors(self, wall: WallStructure) -> None:
        """Validate a complete wall after an atomic door edit."""

        self._validate_wall(wall, exclude_id=wall.id)

    def door_side(
        self, wall: WallStructure, door: WallDoor, client: ClientConnection
    ) -> str:
        """Resolve the approach side, rejecting players who cannot reach the edge."""

        x, y = wall.edge_position(door.offset)
        horizontal = wall.orientation == "horizontal"
        negative = (x, y - 1) if horizontal else (x - 1, y)
        reachable = self.reachable_edges(client)
        if client.elevator_id is None:
            if (*negative, x, y, door.z) in reachable:
                return "negative"
            if (x, y, *negative, door.z) in reachable:
                return "positive"
        # Only an incline rider lacks the ordinary edges of their own floor.
        if not set(own_floor_edges(client)) <= set(reachable):
            raise StructureError("Step off the incline to use doors.")
        raise StructureError("Stand beside the door to use it.")
