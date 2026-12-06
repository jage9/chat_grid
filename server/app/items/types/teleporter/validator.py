"""Teleporter item validation and normalization."""

from __future__ import annotations

from ....coordinates import parse_coordinates, format_coordinates

from ....models import WorldItem
from ...helpers import keep_only_known_params
from .definition import DEFAULT_DESTINATION, PARAM_KEYS


def parse_destination(value: object) -> tuple[int, int, int]:
    """Parse a teleporter transaction using shared authoring coordinate rules."""
    return parse_coordinates(value, label="destination")


def format_destination(destination: tuple[int, int, int]) -> str:
    """Format the persisted teleporter destination with the shared coordinate format."""
    return format_coordinates(destination)


def validate_update(item: WorldItem, next_params: dict) -> dict:
    """Validate a draft destination independently of current platform geometry."""

    raw_destination = next_params.get(
        "destination", item.params.get("destination", DEFAULT_DESTINATION)
    )
    destination = parse_destination(raw_destination)
    next_params["destination"] = format_destination(destination)
    return keep_only_known_params(next_params, PARAM_KEYS)
