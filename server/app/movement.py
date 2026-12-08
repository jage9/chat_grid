"""Canonical one-square walking directions shared by movement intent handlers."""

from __future__ import annotations

from typing import Literal

from .protocol_models.common import FacingDeg

COMPASS_NAMES = (
    "north",
    "northeast",
    "east",
    "southeast",
    "south",
    "southwest",
    "west",
    "northwest",
)
FACING_DEGREES: tuple[FacingDeg, ...] = (0, 45, 90, 135, 180, 225, 270, 315)
FACING_LABELS = {str(index * 45): name for index, name in enumerate(COMPASS_NAMES)}

COMPASS_STEPS = (
    (0, 1),
    (1, 1),
    (1, 0),
    (1, -1),
    (0, -1),
    (-1, -1),
    (-1, 0),
    (-1, 1),
)


def resolve_walk_step(
    dx: int, dy: int, facing_deg: int, relative_to_facing: bool
) -> tuple[int, int]:
    """Rotate a validated compass input into the canonical eight-way heading."""
    if not relative_to_facing or (dx, dy) == (0, 0):
        return dx, dy
    octant = COMPASS_STEPS.index((dx, dy))
    return COMPASS_STEPS[(octant + facing_deg // 45) % len(COMPASS_STEPS)]


def turn_facing(
    facing_deg: FacingDeg, direction: Literal["left", "right"]
) -> FacingDeg:
    """Apply one 45-degree relative turn, wrapping clockwise or counterclockwise."""
    index = FACING_DEGREES.index(facing_deg)
    return FACING_DEGREES[
        (index + (1 if direction == "right" else -1)) % len(FACING_DEGREES)
    ]
