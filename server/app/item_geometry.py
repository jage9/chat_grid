"""Compact inclusive item bounds and position translation."""

from __future__ import annotations

from .protocol_models.common import COORDINATE_LIMIT
from .protocol_models.items import WorldItem
from .protocol_models.spaces import Platform

ITEM_SPAN_LIMIT = 1000
END_COORDINATES = ("endX", "endY", "endZ")
ITEM_DIMENSIONS = (
    ("width", "x", "endX"),
    ("depth", "y", "endY"),
    ("height", "z", "endZ"),
)


def item_bounds(item: WorldItem) -> tuple[int, int, int, int, int, int]:
    """Return start and inclusive end coordinates without enumerating cells."""

    return (
        item.x,
        item.y,
        item.z,
        item.endX if item.endX is not None else item.x,
        item.endY if item.endY is not None else item.y,
        item.endZ if item.endZ is not None else item.z,
    )


def apply_item_size(item: WorldItem, params: dict) -> bool:
    """Move width, depth and height out of `params` onto the item's footprint.

    Each size is measured from the item's own position. Returns whether any
    size was given; raises ValueError for one that isn't 1 to ITEM_SPAN_LIMIT.
    """
    given = False
    for dimension, start, end in ITEM_DIMENSIONS:
        if dimension not in params:
            continue
        given = True
        size = params.pop(dimension)
        if type(size) is not int or not 1 <= size <= ITEM_SPAN_LIMIT:
            raise ValueError(
                f"Item dimensions must be whole numbers between 1 and {ITEM_SPAN_LIMIT}."
            )
        setattr(item, end, getattr(item, start) + size - 1)
    return given


def supports_dimensions(item: WorldItem) -> bool:
    """Return whether the package declares an editable rectangular footprint."""
    from .item_type_handlers import get_item_type_handler

    return get_item_type_handler(item.type).variable_bounds


def item_on_elevation(item: WorldItem, z: int) -> bool:
    """Use the item's inclusive vertical extent."""
    return item.z <= z <= (item.endZ if item.endZ is not None else item.z)


def nearest_item_cell(
    item: WorldItem, x: int, y: int, z: int, *, platform: Platform | None = None
) -> tuple[int, int] | None:
    """Find the nearest occupied cell at z, optionally restricted to one platform."""
    if not item_on_elevation(item, z) or (platform and platform.z != z):
        return None
    start_x, start_y, _, end_x, end_y, _ = item_bounds(item)
    if supports_dimensions(item) and any(
        getattr(item, field) is not None for field in END_COORDINATES
    ):
        if platform:
            start_x, end_x = max(start_x, platform.startX), min(end_x, platform.endX)
            start_y, end_y = max(start_y, platform.startY), min(end_y, platform.endY)
            if start_x > end_x or start_y > end_y:
                return None
        return max(start_x, min(x, end_x)), max(start_y, min(y, end_y))
    cells = (
        (start_x + int(offset.get("x", 0)), start_y + int(offset.get("y", 0)))
        for offset in item.occupiedOffsets
    )
    if platform is not None:
        cells = (cell for cell in cells if platform.contains(*cell, z))
    return min(
        cells, key=lambda cell: (cell[0] - x) ** 2 + (cell[1] - y) ** 2, default=None
    )


def item_occupies_cell(item: WorldItem, x: int, y: int, z: int) -> bool:
    """Check exact occupancy, skipping package geometry for horizontally distant items."""
    end_x = item.endX if item.endX is not None else item.x
    end_y = item.endY if item.endY is not None else item.y
    if not (item.x <= x <= end_x and item.y <= y <= end_y):
        dx, dy = x - item.x, y - item.y
        if not any(
            int(offset.get("x", 0)) == dx and int(offset.get("y", 0)) == dy
            for offset in item.occupiedOffsets
        ):
            return False
    return nearest_item_cell(item, x, y, z) == (x, y)


def list_item_point(
    item: WorldItem, x: int, y: int, z: int
) -> tuple[int, int, int] | None:
    """Return the nearest occupied point for the item list and its command offer."""
    if item.carrierId:
        return None
    elevation = max(item.z, min(z, item.endZ if item.endZ is not None else item.z))
    cell = nearest_item_cell(item, x, y, elevation)
    return (*cell, elevation) if cell is not None else None


def validate_item_bounds(item: WorldItem, *, stowed: bool = False) -> None:
    """Check dimensions even when a held item's footprint overhangs the grid."""

    starts = (item.x, item.y, item.z)
    ends = item_bounds(item)[3:]
    for start, end in zip(starts, ends):
        if abs(start) > COORDINATE_LIMIT or (
            not stowed and abs(end) > COORDINATE_LIMIT
        ):
            raise ValueError("Item coordinates must be between -1000000 and 1000000.")
        if end < start:
            raise ValueError(
                "Ending coordinates must be at or beyond the starting coordinates."
            )
        if end - start + 1 > ITEM_SPAN_LIMIT:
            raise ValueError("Item dimensions cannot exceed 1000 cells on any axis.")
    if starts != ends and not supports_dimensions(item):
        raise ValueError("This item does not support editable dimensions.")


def move_item(item: WorldItem, x: int, y: int, z: int) -> None:
    """Translate the anchor and optional endpoints together, preserving dimensions."""

    for field, old, new in zip(END_COORDINATES, (item.x, item.y, item.z), (x, y, z)):
        endpoint = getattr(item, field)
        if endpoint is not None:
            setattr(item, field, endpoint + new - old)
    item.x, item.y, item.z = x, y, z
