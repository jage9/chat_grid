"""Authoritative World Builder elevators: ordered stops, settings and durable state."""

from __future__ import annotations

import json
import logging
from collections.abc import Iterable, Mapping
from pathlib import Path
from typing import TYPE_CHECKING
import uuid

from pydantic import ValidationError

from .legacy_elevators import convert_legacy_elevators
from .platform_service import PlatformService
from .protocol_models.spaces import Elevator, ElevatorStop
from .state_files import read_state_text, set_aside_unreadable, write_json_atomic

if TYPE_CHECKING:
    from .item_service import ItemService

MAX_ELEVATORS = 1000

LOGGER = logging.getLogger("chgrid.server.elevator")


class ElevatorError(ValueError):
    """Describe rejected elevator geometry or a missing elevator."""


class ElevatorService:
    """Own elevators using the shared platform geometry and save codecs."""

    def __init__(self, *, state_file: Path | None, geometry: PlatformService) -> None:
        """Load elevators; an unreadable file is set aside rather than lost."""
        self.state_file = state_file
        self.geometry = geometry
        self.elevators: dict[str, Elevator] = {}
        if state_file is not None:
            try:
                raw = read_state_text(state_file)
                if raw is not None:
                    self.restore_state(json.loads(raw))
            except Exception as exc:
                if not set_aside_unreadable(state_file, exc):
                    self.state_file = None

    def at(self, x: int, y: int, z: int) -> Elevator | None:
        """Return the elevator that serves a stop on this square."""
        return next(
            (
                elevator
                for elevator in self.elevators.values()
                if elevator.served_at(x, y, z) is not None
            ),
            None,
        )

    def add(self, values: Mapping[str, object]) -> Elevator:
        """Create one validated elevator."""
        if len(self.elevators) >= MAX_ELEVATORS:
            raise ElevatorError("The world has reached its elevator limit.")
        elevator = self.candidate({**values, "id": str(uuid.uuid4())})
        self.elevators[elevator.id] = elevator
        return elevator

    def update(self, elevator_id: str, values: Mapping[str, object]) -> Elevator:
        """Validate the complete replacement before applying partial edits."""
        current = self.get(elevator_id)
        elevator = self.candidate(
            {**current.model_dump(exclude={"live"}), **values, "id": current.id}
        )
        self.elevators[elevator.id] = elevator
        return elevator

    def remove(self, elevator_id: str) -> Elevator:
        """Remove and return one elevator."""
        elevator = self.get(elevator_id)
        del self.elevators[elevator_id]
        return elevator

    def dump_state(self) -> list[dict]:
        """Use one canonical representation for live saves and checkpoints."""
        return [
            elevator.model_dump(mode="json", exclude={"live", "sortKey", "listEntry"})
            for elevator in self.elevators.values()
        ]

    def restore_state(self, raw: object) -> None:
        """Validate a whole dataset before replacing the live elevators."""
        if not isinstance(raw, list) or len(raw) > MAX_ELEVATORS:
            raise ElevatorError("Elevator state must be a list within the world limit.")
        loaded: dict[str, Elevator] = {}
        for entry in raw:
            elevator = Elevator.model_validate(entry)
            if elevator.id in loaded:
                raise ElevatorError("Duplicate elevator id.")
            self.validate(elevator, others=loaded)
            loaded[elevator.id] = elevator
        self.elevators = loaded

    def save_state(self) -> None:
        """Atomically persist the same representation captured by checkpoints."""
        if self.state_file is not None:
            write_json_atomic(self.state_file, self.dump_state())

    def validate(
        self, elevator: Elevator, *, others: Mapping[str, Elevator] | None = None
    ) -> None:
        """Require that no stop is shared with another elevator.

        Unsupported landings are left to World issues, so work in progress saves.
        """
        mine = {(s.x, s.y, s.z) for s in elevator.stops}
        for other in (self.elevators if others is None else others).values():
            if other.id != elevator.id and mine & {
                (s.x, s.y, s.z) for s in other.stops
            }:
                raise ElevatorError("Elevators cannot share a stop.")

    def issues(self, legacy: list[dict] | None = None) -> list[str]:
        """Describe elevators that cannot be used as authored, for World issues.

        `legacy` holds saved elevator items that have not converted yet.
        """
        found = convert_legacy_elevators(legacy, self.dump_state())[2] if legacy else []
        for elevator in sorted(
            self.elevators.values(), key=lambda e: e.name.casefold()
        ):
            # Two stops on one square are work in progress until one moves.
            places = [(s.x, s.y, s.z) for s in elevator.stops]
            found.extend(
                f"Elevator {elevator.name} has more than one stop at {x}, {y}, {z}. "
                "Move or remove one."
                for x, y, z in sorted({p for p in places if places.count(p) > 1})
            )
            served = len(elevator.served)
            if served < 2:
                found.append(
                    f"Elevator {elevator.name} serves "
                    + ("no stops" if not served else "only one stop")
                    + ", so it can't take anyone anywhere. Add a stop or stop bypassing one."
                )
                if not served:
                    continue
            # Waypoints may be anywhere; only stops the car serves need a platform.
            open_air = [
                s for s in elevator.served if not self.geometry.contains(s.x, s.y, s.z)
            ]
            if len(open_air) == len(elevator.served):
                found.append(
                    f"Elevator {elevator.name} has no stop on a platform, so nobody can board it."
                )
                continue
            found.extend(
                f"Elevator {elevator.name}, stop at {s.x}, {s.y}, {s.z} has no platform. "
                "Riders leaving there land on the platform below, or stay aboard."
                for s in open_air
            )
        return found

    def adopt_legacy(self, items: ItemService) -> None:
        """Convert elevators the item store set aside, then save both stores.

        An elevator that cannot be converted keeps its saved item record and is
        reported in World issues until a later start converts it.
        """
        if not items.legacy_elevators:
            return
        kept, converted, problems = convert_legacy_elevators(
            items.legacy_elevators, self.dump_state()
        )
        for problem in problems:
            LOGGER.warning(problem)
        self.restore_state(converted)
        items.legacy_elevators = kept
        self.save_state()
        items.save_state()

    def get(self, elevator_id: str) -> Elevator:
        """Return one elevator or explain that it is gone."""
        elevator = self.elevators.get(elevator_id)
        if elevator is None:
            raise ElevatorError("Elevator not found.")
        return elevator

    def candidate(self, values: Mapping[str, object]) -> Elevator:
        """Validate values as a complete elevator without storing it."""
        try:
            elevator = Elevator.model_validate(dict(values))
        except ValidationError as exc:
            raise ElevatorError(str(exc.errors()[0]["msg"])) from exc
        self.validate(elevator)
        return elevator


def vertical_stops(
    x: int, y: int, heights: Iterable[int], previous: Iterable[ElevatorStop] = ()
) -> list[ElevatorStop]:
    """Stops at the given heights in one shaft, keeping ids of heights kept."""
    by_z = {stop.z: stop.id for stop in previous if (stop.x, stop.y) == (x, y)}
    return [
        ElevatorStop(id=by_z.get(z) or uuid.uuid4().hex[:12], x=x, y=y, z=z)
        for z in heights
    ]
