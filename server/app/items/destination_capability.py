"""Compose an editable destination with the grid's ordinary teleport action."""

from __future__ import annotations

import re

from ..protocol_models.common import COORDINATE_LIMIT
from ..protocol_models.items import WorldItem
from ..item_types import ItemUseResult
from .capabilities import CapabilityActions, ItemCapability
from .use_text_capability import UseText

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


def validate_update(item: WorldItem, next_params: dict) -> dict:
    """Validate a draft destination independently of current platform geometry."""

    raw_destination = next_params.get(
        "destination", item.params.get("destination", DEFAULT_DESTINATION)
    )
    destination = parse_destination(raw_destination)
    return {"destination": format_destination(destination)}


def use_destination(item: WorldItem, nickname: str) -> ItemUseResult:
    """Request the shared transition to the item's current authored destination."""
    destination = parse_destination(item.params.get("destination", DEFAULT_DESTINATION))
    return ItemUseResult(
        self_message="",
        others_message="",
        teleport_destination=destination,
        result_text=format_destination(destination),
    )


DESTINATION_USE_TEXT = UseText(
    "You teleport to {result}.", "{actor} teleports to {result}."
)


def destination_capability() -> ItemCapability:
    """Own destination metadata, syntax and primary use while the grid checks the landing."""
    return ItemCapability(
        "destination",
        defaults={"destination": DEFAULT_DESTINATION},
        editable=("destination",),
        metadata={
            "destination": {
                "valueType": "coordinates",
                "label": "Destination",
                "tooltip": "Destination coordinates as x, y, z.",
                "range": {"min": -COORDINATE_LIMIT, "max": COORDINATE_LIMIT, "step": 1},
                "maxLength": MAX_DESTINATION_LENGTH,
            }
        },
        validate=validate_update,
        hydrate=lambda item, raw, geometry: item.params.update(
            validate_update(item, item.params)
        ),
        actions=CapabilityActions(use_item=use_destination),
    )
