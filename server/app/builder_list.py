"""Server-owned list text for World Builder entities; `landmarks` orders them."""

from typing import TYPE_CHECKING, TypeVar

from .builder_catalog import builder_catalog

from .protocol_models.spaces import (
    Elevator,
    AmbianceRegion,
    Incline,
    NamedRegion,
    Platform,
    Travelator,
    WallStructure,
)

Entity = TypeVar(
    "Entity",
    Platform,
    NamedRegion,
    WallStructure,
    AmbianceRegion,
    Travelator,
    Incline,
    Elevator,
)

if TYPE_CHECKING:
    from .structure_service import StructureService


def public_wall(service: "StructureService", wall: WallStructure) -> WallStructure:
    """Project the door list and expose creation only on supported free edges."""
    projected = with_list_entry(wall)
    choices = [
        {key: row[key] for key in ("id", "label", "tooltip")}
        for row in builder_catalog([])["door"]
        if row.get("context") == "list"
        and next(service.door_positions(wall), None) is not None
    ]
    choices.extend(
        door.listEntry for door in projected.doors if door.listEntry is not None
    )
    return projected.model_copy(update={"doorActions": choices})


def with_list_entry(entity: Entity) -> Entity:
    """Attach canonical list text without changing authored fields."""
    floor = (
        min(stop.z for stop in entity.stops)
        if isinstance(entity, Elevator)
        else entity.z
        if isinstance(entity, Platform)
        else entity.lowerZ
        if isinstance(entity, Incline)
        else entity.startZ
        if isinstance(entity, (NamedRegion, AmbianceRegion, WallStructure))
        else entity.floorZ
    )
    name = entity.title if isinstance(entity, WallStructure) else entity.name
    if isinstance(entity, Elevator):
        count = len(entity.stops)
        label = f"{name}, {count} {'stop' if count == 1 else 'stops'}"
        kind = "elevator"
    elif isinstance(entity, Incline):
        label = (
            f"{name}, {entity.startX}, {entity.startY} to "
            f"{entity.endX}, {entity.endY}, elevation {entity.startZ} to {entity.end_tenths / 10:g}"
        )
        kind = "incline"
    elif isinstance(entity, WallStructure):
        elevation = str(floor)
        if entity.endZ != floor:
            elevation += f" to {entity.endZ}"
        label = (
            f"{name}, {entity.length} squares, {entity.orientation}, "
            f"start {entity.startX}, {entity.startY}, elevation {elevation}"
        )
        kind = "wall"
    else:
        elevation = str(floor)
        if isinstance(entity, (NamedRegion, AmbianceRegion)) and entity.endZ != floor:
            elevation += f" to {entity.endZ}"
        label = (
            f"{name}, {entity.startX}, {entity.startY} to "
            f"{entity.endX}, {entity.endY}, elevation {elevation}"
        )
        kind = (
            "platform"
            if isinstance(entity, Platform)
            else "region"
            if isinstance(entity, NamedRegion)
            else "ambiance"
            if isinstance(entity, AmbianceRegion)
            else "travelator"
        )
    values: dict[str, object] = {
        "listEntry": {
            "id": entity.id,
            "label": label,
            "tooltip": {
                "elevator": "Edit the stops, timing, sound and position of this elevator.",
                "incline": "Edit the climbing route, step timing and allowed entry ends.",
                "wall": "Edit this wall run, its sound blocking and its doors.",
                "platform": "Edit the platform boundaries, elevation and walking surface.",
                "region": "Edit the name and boundaries announced for this area.",
                "ambiance": "Edit this region's sound, boundaries, volume and effects.",
                "travelator": "Edit the moving sidewalk's route, direction and speed.",
            }[kind],
        },
    }
    if isinstance(entity, WallStructure):
        values["doors"] = [
            door.model_copy(
                update={
                    "listEntry": {
                        "id": door.id,
                        "label": f"{door.title}, edge {door.offset + 1}"
                        + (
                            f", elevation {door.z}"
                            if entity.startZ != entity.endZ
                            else ""
                        ),
                        "tooltip": "Edit this door's name, keypad protection and relocking time.",
                    }
                }
            )
            for door in sorted(entity.doors, key=lambda door: (door.offset, door.z))
        ]
    return entity.model_copy(update=values)
