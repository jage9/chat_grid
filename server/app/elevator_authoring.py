"""Server-owned elevator field projections and stateless authoring previews."""

from __future__ import annotations

import re
from collections.abc import Callable, Mapping
from copy import deepcopy
from math import hypot

from pydantic import ValidationError

from .builder_catalog import builder_catalog
from .elevator_service import (
    ElevatorError,
    ElevatorService,
    route_stops,
    vertical_stops,
)
from .entity_authoring import AuthoredKind, draft_values
from .protocol_models.builder import (
    ElevatorActionResultPacket,
    ElevatorAuthoringResultPacket,
    ElevatorRemovePacket,
    ElevatorUpsertPacket,
)
from .protocol_models.common import COORDINATE_LIMIT
from .protocol_models.spaces import MAX_ELEVATOR_STOPS, Elevator
from .property_controls import resolve_adjustment, stepped_number

DEFAULT_HEIGHTS = (0, 40)


def candidate(values: Mapping[str, object]) -> Elevator:
    """Validate field types and limits without requiring platform support."""
    values = {
        key: value
        for key, value in values.items()
        if key not in {"sortKey", "listEntry", "live"}
    }
    if isinstance(values.get("name"), str):
        values["name"] = str(values["name"]).strip()
    try:
        return Elevator.model_validate({**values, "id": values.get("id", "draft")})
    except ValidationError as exc:
        raise ElevatorError(
            str(exc.errors()[0]["msg"]).removeprefix("Value error, ")
        ) from exc


def new_draft(x: int, y: int, z: int) -> Elevator:
    """Seed a draft whose shaft is the builder's square, parked at their height."""
    stops = vertical_stops(x, y, sorted({*DEFAULT_HEIGHTS, z}))
    landing = next(stop for stop in stops if stop.z == z)
    return candidate(
        {"stops": [s.model_dump() for s in stops], "landingStopId": landing.id}
    )


def parse_stops(value: object) -> list[tuple[int, int, int]]:
    """Parse ordered `x, y, z` stops separated by semicolons."""
    entries = [entry for entry in str(value).split(";") if entry.strip()]
    stops = []
    for entry in entries:
        fields = entry.split(",")
        if len(fields) != 3 or any(
            not re.fullmatch(r"[+-]?\d+", field.strip()) for field in fields
        ):
            raise ElevatorError(
                "Write each stop as x, y, z in whole numbers, separated by semicolons."
            )
        x, y, z = (int(field.strip()) for field in fields)
        stops.append((x, y, z))
    if not 2 <= len(stops) <= MAX_ELEVATOR_STOPS:
        raise ElevatorError(f"Use between 2 and {MAX_ELEVATOR_STOPS} stops.")
    if len(set(stops)) != len(stops):
        raise ElevatorError("Stops must be at distinct places.")
    if any(abs(c) > COORDINATE_LIMIT for stop in stops for c in stop):
        raise ElevatorError("Stop coordinates must be between -1000000 and 1000000.")
    return stops


def format_stops(elevator: Elevator) -> str:
    """The Stops field's text: each stop's x, y, z in travel order."""
    return "; ".join(f"{s.x}, {s.y}, {s.z}" for s in elevator.stops)


def _visible(row: dict, values: Mapping[str, object]) -> bool:
    for key, expected in row.get("visibleWhen", {}).items():
        actual = values.get(key)
        if expected == "!" and not actual:
            return False
        if expected != "!" and actual != expected:
            return False
    return True


def project(elevator: Elevator, *, existing: bool) -> list[dict]:
    """Return ordered fields with authoritative values, hiding inapplicable ones."""
    shaft = elevator.stops[0]
    values: dict[str, object] = {
        **draft_values(elevator),
        "x": shaft.x,
        "y": shaft.y,
        "stops": format_stops(elevator),
    }
    context = "existing" if existing else "draft"
    result = []
    for row in deepcopy(builder_catalog([])["elevator"]):
        if row.get("context") not in (None, context) or not _visible(row, values):
            continue
        row.pop("visibleWhen", None)
        field = row["id"]
        if field == "emitEffects":
            row["displayValue"] = f"{len(elevator.emitEffects)} effects"
        elif field in values:
            row["value"] = values[field]
        if field == "delete":
            row["confirmation"] = f"Delete {elevator.name}?"
        result.append(row)
    return result


def set_field(
    elevator: Elevator,
    field: str | None,
    value: object,
    operation: str | None = None,
) -> Elevator:
    """Apply one field, resolving relative steps on the projected value."""
    rows = {
        row["id"]: row
        for row in deepcopy(builder_catalog([])["elevator"])
        if "valueType" in row and row["valueType"] != "effects"
    }
    row = rows.get(field or "")
    if row is None:
        raise ElevatorError("Unknown elevator property.")
    current = {r["id"]: r.get("value") for r in project(elevator, existing=False)}
    if operation is not None:
        try:
            if row["valueType"] == "boolean":
                value = not current.get(field)
            else:
                value = resolve_adjustment(current.get(field), row, operation)
        except ValueError as exc:
            raise ElevatorError(str(exc)) from exc
    values = draft_values(elevator)
    shaft = elevator.stops[0]
    if field == "stops":
        stops = route_stops(parse_stops(value), elevator.stops)
        old = elevator.landing
        # Stay parked where the car is, or at the nearest remaining stop.
        parked = min(
            stops,
            key=lambda s: (hypot(s.x - old.x, s.y - old.y, s.z - old.z), s.z),
        )
        values["stops"] = [s.model_dump() for s in stops]
        values["landingStopId"] = parked.id
    elif row["valueType"] == "number":
        if isinstance(value, bool) or not isinstance(value, (int, float)):
            raise ElevatorError("Enter a number for this property.")
        limits = row["range"]
        if not limits["min"] <= value <= limits["max"]:
            raise ElevatorError(
                f"Keep {row['label'].lower()} from {limits['min']} to {limits['max']}."
            )
        number = stepped_number(value, limits)
        if field in {"x", "y"}:
            if number != int(number):
                raise ElevatorError("Enter a whole number.")
            shift = int(number) - getattr(shaft, str(field))
            values["stops"] = [
                {**s.model_dump(), str(field): getattr(s, str(field)) + shift}
                for s in elevator.stops
            ]
        else:
            values[str(field)] = number
    elif row["valueType"] == "boolean":
        if not isinstance(value, bool):
            raise ElevatorError("Choose on or off.")
        values[str(field)] = value
    else:
        if not isinstance(value, str):
            raise ElevatorError("Enter text for this property.")
        values[str(field)] = value.strip() if field == "emitSound" else value
    return candidate({**values, "id": elevator.id})


def authored_kind(
    service: ElevatorService,
    *,
    guard: Callable[[Elevator, Elevator | None], None],
    public: Callable[[Elevator], Elevator],
    check_sound: Callable[[str], None],
) -> AuthoredKind[Elevator]:
    """Bind elevator projections and packets to the shared authoring flow.

    `guard` keeps stops fixed while the car is in use; `public` attaches the
    car's live state to broadcasts. `check_sound` accepts a newly chosen sound
    the car can play, raising ValueError otherwise.
    """

    def sound_checked(elevator: Elevator) -> Elevator:
        if elevator.emitSound:
            if not elevator.emitSound.startswith("sound:"):
                raise ElevatorError("Choose this sound from the sound library.")
            try:
                check_sound(elevator.emitSound)
            except ValueError as exc:
                raise ElevatorError(str(exc)) from exc
        return elevator

    def checked_field(
        elevator: Elevator, field: str | None, value: object, operation: str | None
    ) -> Elevator:
        edited = set_field(elevator, field, value, operation)
        return sound_checked(edited) if field == "emitSound" else edited

    return AuthoredKind(
        noun="elevator",
        error=ElevatorError,
        entities=lambda: service.elevators,
        add=service.add,
        update=service.update,
        remove=service.remove,
        candidate=lambda values: sound_checked(candidate(values)),
        new_draft=new_draft,
        project=project,
        set_field=checked_field,
        upsert=lambda elevator: ElevatorUpsertPacket(elevator=public(elevator)),
        removed=lambda elevator_id: ElevatorRemovePacket(elevatorId=elevator_id),
        result=lambda entity_id, **values: ElevatorAuthoringResultPacket(
            elevatorId=entity_id, **values
        ),
        action_result=lambda entity_id, **values: ElevatorActionResultPacket(
            elevatorId=entity_id, **values
        ),
        guard=guard,
        creation_notice=lambda elevator: (
            "No stop is on a platform. See World issues."
            if not any(service.geometry.contains(s.x, s.y, s.z) for s in elevator.stops)
            else ""
        ),
    )
