"""Canonical signed world-coordinate parsing and formatting for authoring domains."""

from __future__ import annotations

import re

COORDINATE_LIMIT = 1_000_000
COORDINATE_TEXT_MAX_LENGTH = 100
_COORDINATES = re.compile(
    r"\s*([+-]?[0-9]+)\s*,\s*([+-]?[0-9]+)\s*,\s*([+-]?[0-9]+)\s*"
)


def parse_coordinates(
    value: object, *, label: str = "Coordinates"
) -> tuple[int, int, int]:
    """Require exactly three ASCII signed integers within the authored world bounds."""
    if not isinstance(value, str):
        raise ValueError(f"{label} must contain exactly three integers: x, y, z.")
    if len(value) > COORDINATE_TEXT_MAX_LENGTH:
        raise ValueError(
            f"{label} must be {COORDINATE_TEXT_MAX_LENGTH} characters or less."
        )
    match = _COORDINATES.fullmatch(value)
    if match is None:
        raise ValueError(f"{label} must contain exactly three integers: x, y, z.")
    point = tuple(int(coordinate) for coordinate in match.groups())
    if any(abs(coordinate) > COORDINATE_LIMIT for coordinate in point):
        raise ValueError(
            f"Coordinates must be between {-COORDINATE_LIMIT} and {COORDINATE_LIMIT}."
        )
    return point[0], point[1], point[2]


def format_coordinates(point: tuple[int, int, int]) -> str:
    """Serialize an accepted coordinate transaction in canonical X, Y, Z order."""
    return ", ".join(str(coordinate) for coordinate in point)
