"""Convert elevators saved as items into World Builder elevators.

Elevators used to be an item type. Saves and checkpoints made before they
moved into World Builder still hold them as item records; this takes those
records out of the items and returns them as elevators, keeping their name,
stops, timing, sound settings and last landing. Each legacy stop height is
placed at the elevator item's x and y. A record that cannot convert stays
among the items, unchanged, so a later start can try again. Running it again
after everything converted finds nothing to do. Remove it once no such saves
remain.
"""

from __future__ import annotations

import hashlib
import logging
from typing import Any

from pydantic import ValidationError

from .protocol_models.spaces import Elevator, ElevatorStop

LOGGER = logging.getLogger("chgrid.server.elevator")

_SETTINGS = (
    "doorOpenSeconds",
    "speed",
    "emitSound",
    "emitVolume",
    "emitRange",
    "emitSoundSpeed",
    "emitSoundTempo",
    "emitInitialDelay",
    "emitLoopDelay",
    "emitEffects",
    "directional",
    "facing",
)


def _stop_id(elevator_id: str, z: int) -> str:
    """A stable stop id, so converting the same record twice agrees."""
    return hashlib.sha1(f"{elevator_id}:{z}".encode()).hexdigest()[:12]  # nosec B324


def _convert(record: dict[str, Any]) -> Elevator:
    """Build an elevator from one saved elevator item record."""
    raw_params = record.get("params")
    params: dict[str, Any] = raw_params if isinstance(raw_params, dict) else {}
    x, y = int(record["x"]), int(record["y"])
    raw = params.get("floorZs", [0, 40])
    heights = (
        sorted({int(z) for z in raw if type(z) is int}) if isinstance(raw, list) else []
    )
    if len(heights) < 2:
        raise ValueError("it has fewer than two stops")
    stops = [ElevatorStop(id=_stop_id(record["id"], z), x=x, y=y, z=z) for z in heights]
    parked = params.get("currentZ")
    parked = parked if type(parked) is int else heights[0]
    landing = min(stops, key=lambda stop: (abs(stop.z - parked), stop.z))
    name = str(record.get("title") or "").strip()[:100] or "Elevator"
    base = {
        "id": record["id"],
        "name": name,
        "stops": stops,
        "landingStopId": landing.id,
    }
    settings = {key: params[key] for key in _SETTINGS if key in params}
    try:
        return Elevator.model_validate({**base, **settings})
    except ValidationError:
        kept = {}
        for key, value in settings.items():
            try:
                Elevator.model_validate({**base, key: value})
            except ValidationError:
                LOGGER.warning(
                    "elevator %s setting %s was invalid and reset", record["id"], key
                )
                continue
            kept[key] = value
        return Elevator.model_validate({**base, **kept})


def convert_legacy_elevators(
    items: list[Any], elevators: list[Any]
) -> tuple[list[Any], list[Any], list[str]]:
    """Move saved elevator items into the elevator list.

    Returns the remaining item records, which keep every elevator that could
    not be converted, the elevators with the converted ones added, and a
    description of each elevator that could not be converted.
    """
    legacy = [r for r in items if isinstance(r, dict) and r.get("type") == "elevator"]
    if not legacy:
        return items, elevators, []
    remaining = [
        r for r in items if not (isinstance(r, dict) and r.get("type") == "elevator")
    ]
    kept = []
    result = list(elevators)
    taken = {
        (stop["x"], stop["y"], stop["z"])
        for entry in elevators
        if isinstance(entry, dict)
        for stop in entry.get("stops", [])
        if isinstance(stop, dict)
    }
    known = {entry.get("id") for entry in elevators if isinstance(entry, dict)}
    problems = []
    for record in legacy:
        title = record.get("title") or "Elevator"
        try:
            if record.get("id") in known:
                continue
            elevator = _convert(record)
            places = {(s.x, s.y, s.z) for s in elevator.stops}
            if places & taken:
                raise ValueError("another elevator already stops on the same square")
        except (KeyError, TypeError, ValueError) as exc:
            problems.append(
                f"Elevator {title} at {record.get('x')}, {record.get('y')} could not be "
                f"moved into World Builder because {exc}. Its saved record is kept "
                "and converts on the next start once that is fixed."
            )
            kept.append(record)
            continue
        taken |= places
        known.add(elevator.id)
        result.append(
            elevator.model_dump(mode="json", exclude={"live", "sortKey", "listEntry"})
        )
    return remaining + kept, result, problems
