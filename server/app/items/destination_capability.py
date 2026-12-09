"""Read and write x, y, z destinations, as Teleport actions and the start square use them."""

from __future__ import annotations

import re

from ..protocol_models.common import COORDINATE_LIMIT

DEFAULT_DESTINATION = "0, 0, 0"
MAX_DESTINATION_LENGTH = 100

_DESTINATION_PATTERN = re.compile(
    r"\s*([+-]?[0-9]+)\s*,\s*([+-]?[0-9]+)\s*,\s*([+-]?[0-9]+)\s*"
)


def parse_destination(value: object) -> tuple[int, int, int]:
    """Parse three integer coordinates within the authored world limits."""

    if not isinstance(value, str):
        raise ValueError("destination must contain exactly three integers: x, y, z.")
    if len(value) > MAX_DESTINATION_LENGTH:
        raise ValueError(
            f"destination must be {MAX_DESTINATION_LENGTH} characters or less."
        )
    match = _DESTINATION_PATTERN.fullmatch(value)
    if match is None:
        raise ValueError("destination must contain exactly three integers: x, y, z.")
    x, y, z = (int(coordinate) for coordinate in match.groups())
    if any(abs(coordinate) > COORDINATE_LIMIT for coordinate in (x, y, z)):
        raise ValueError(
            f"Coordinates must be between {-COORDINATE_LIMIT} and {COORDINATE_LIMIT}."
        )
    return x, y, z


def format_destination(destination: tuple[int, int, int]) -> str:
    """Format destination coordinates in the canonical editable form."""

    return ", ".join(str(coordinate) for coordinate in destination)
