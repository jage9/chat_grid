"""Project nearby door controls and discovery labels from canonical world state."""

from .client import ClientConnection
from .structure_service import StructureError, StructureService


def available_actions(
    structures: StructureService, client: ClientConnection
) -> list[dict]:
    """Inspect only the neighboring edges and return their applicable door actions.

    One wall can hold several doors on the same edge at different elevations;
    each reachable edge offers only the door at its own elevation.
    """
    if client.elevator_id is not None:
        return []
    targets = []
    seen = set()
    edges = structures.reachable_edges(client)
    for x, y, nx, ny, floor in edges:
        for wall, door in structures.crossings_for_move(
            x=x, y=y, z=floor, next_x=nx, next_y=ny
        ):
            if door is None or door.id in seen:
                continue
            seen.add(door.id)
            try:
                side = structures.door_side(wall, door, client)
            except StructureError:
                continue
            direction = (
                ("north" if side == "negative" else "south")
                if wall.orientation == "horizontal"
                else ("east" if side == "negative" else "west")
            )
            label = f"{door.title}, {direction}"
            discovery = f"Door {direction}"
            if door.title.strip().casefold() != "door":
                discovery += f" ({door.title})"
            if wall.startZ != wall.endZ and any(
                (ex, ey) == (nx, ny) and z != floor for _, _, ex, ey, z in edges
            ):
                label += f", elevation {door.z}"
                discovery += f", elevation {door.z}"
            target = {
                "structureId": wall.id,
                "doorId": door.id,
                "revision": door.revision,
                "direction": direction,
                "label": label,
                "discoveryLabel": discovery,
            }
            if (
                door.unlockMode == "keypad"
                and door.hasPin
                and (door.isLocked or not door.isOpen)
            ):
                operation = "Unlock" if door.isLocked else "Lock"
                target["secondaryLabel"] = f"{operation} {label}"
            targets.append(target)
    return targets
