"""Server-owned elevator field projections and stateless authoring previews."""

from __future__ import annotations

from collections.abc import Callable, Mapping
from copy import deepcopy

from pydantic import ValidationError

from .builder_catalog import builder_catalog
from .elevator_service import (
    ElevatorError,
    ElevatorService,
    vertical_stops,
)
from .entity_authoring import AuthoredKind, draft_values
from .protocol_models.builder import (
    ElevatorActionResultPacket,
    ElevatorAuthoringResultPacket,
    ElevatorRemovePacket,
    ElevatorUpsertPacket,
)
from .protocol_models.spaces import Elevator
from .property_controls import resolve_adjustment, stepped_number


def candidate(values: Mapping[str, object]) -> Elevator:
    """Validate field types and limits without requiring platform support."""
    values = {
        key: value for key, value in values.items() if key not in {"listEntry", "live"}
    }
    if isinstance(values.get("name"), str):
        values["name"] = str(values["name"]).strip()
    try:
        return Elevator.model_validate({**values, "id": values.get("id", "draft")})
    except ValidationError as exc:
        raise ElevatorError(
            str(exc.errors()[0]["msg"]).removeprefix("Value error, ")
        ) from exc


def new_draft(x: int, y: int, z: int, name: str = "") -> Elevator:
    """Seed a draft with one stop where the builder stands, parked there.

    A blank `name` lets the stop be announced by its floor's name.
    """
    (stop,) = vertical_stops(x, y, [z])
    stop.name = name
    return candidate({"stops": [stop.model_dump()], "landingStopId": stop.id})


def _visible(row: dict, values: Mapping[str, object]) -> bool:
    for key, expected in row.get("visibleWhen", {}).items():
        actual = values.get(key)
        if expected == "!" and not actual:
            return False
        if expected != "!" and actual != expected:
            return False
    return True


def project(
    elevator: Elevator,
    *,
    existing: bool,
    sound_name: Callable[[str], str | None] = lambda reference: None,
) -> list[dict]:
    """Return ordered fields with authoritative values, hiding inapplicable ones.

    `sound_name` reads a library reference as players know it.
    """
    values: dict[str, object] = draft_values(elevator)
    context = "existing" if existing else "draft"
    result = []
    for row in deepcopy(builder_catalog([])["elevator"]):
        if row.get("context") not in (None, context) or not _visible(row, values):
            continue
        row.pop("visibleWhen", None)
        field = row["id"]
        if field in {"emitEffects", "outsideEmitEffects"}:
            row["displayValue"] = f"{len(getattr(elevator, field))} effects"
        elif field == "stops":
            row["displayValue"] = f"{len(elevator.stops)} stops"
        elif field in values:
            row["value"] = values[field]
        if field in {"emitSound", "outsideEmitSound"} and (
            name := sound_name(str(values[field]))
        ):
            row["displayValue"] = name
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
        if "valueType" in row and row["valueType"] not in {"effects", "stops"}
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
    if row["valueType"] == "number":
        if isinstance(value, bool) or not isinstance(value, (int, float)):
            raise ElevatorError("Enter a number for this property.")
        limits = row["range"]
        if not limits["min"] <= value <= limits["max"]:
            raise ElevatorError(
                f"Keep {row['label'].lower()} from {limits['min']} to {limits['max']}."
            )
        values[str(field)] = stepped_number(value, limits)
    elif row["valueType"] == "boolean":
        if not isinstance(value, bool):
            raise ElevatorError("Choose on or off.")
        values[str(field)] = value
    else:
        if not isinstance(value, str):
            raise ElevatorError("Enter text for this property.")
        if row["valueType"] == "sound":
            value = value.strip()
            if value == "none":
                value = ""
        values[str(field)] = value
    return candidate({**values, "id": elevator.id})


def authored_kind(
    service: ElevatorService,
    *,
    guard: Callable[[Elevator, Elevator | None], None],
    public: Callable[[Elevator], Elevator],
    check_sound: Callable[[str], None],
    sound_name: Callable[[str], str | None] = lambda reference: None,
    place_name: Callable[[int, int, int], str] = lambda x, y, z: "",
) -> AuthoredKind[Elevator]:
    """Bind elevator projections and packets to the shared authoring flow.

    `guard` keeps stops fixed while the car is in use; `public` attaches the
    car's live state to broadcasts. `check_sound` accepts a newly chosen sound
    the car can play, raising ValueError otherwise. `place_name` names a new
    elevator's first stop after where the builder stands.
    """

    def sound_checked(elevator: Elevator, field: str | None = None) -> Elevator:
        for selected in (field,) if field else ("emitSound", "outsideEmitSound"):
            reference = getattr(elevator, selected)
            if not reference:
                continue
            if not reference.startswith("sound:"):
                raise ElevatorError("Choose this sound from the sound library.")
            try:
                check_sound(reference)
            except ValueError as exc:
                raise ElevatorError(str(exc)) from exc
        return elevator

    def checked_field(
        elevator: Elevator, field: str | None, value: object, operation: str | None
    ) -> Elevator:
        edited = set_field(elevator, field, value, operation)
        return (
            sound_checked(edited, field)
            if field in {"emitSound", "outsideEmitSound"}
            else edited
        )

    return AuthoredKind(
        noun="elevator",
        error=ElevatorError,
        entities=lambda: service.elevators,
        add=service.add,
        update=service.update,
        remove=service.remove,
        candidate=lambda values: sound_checked(candidate(values)),
        new_draft=lambda x, y, z: new_draft(x, y, z, place_name(x, y, z)),
        project=lambda elevator, existing: project(
            elevator, existing=existing, sound_name=sound_name
        ),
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
