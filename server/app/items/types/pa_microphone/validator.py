"""PA microphone validation."""

from __future__ import annotations

from ....protocol_models.items import WorldItem
from ...helpers import keep_only_known_params
from .definition import (
    DEFAULT_PARAMS,
    MAX_SENSITIVITY,
    MIN_SENSITIVITY,
    MODES,
    OUTSIDE_OPTIONS,
    PARAM_KEYS,
)


def _whole(value: object, name: str, low: int, high: int) -> int:
    if isinstance(value, bool) or not isinstance(value, (int, float)):
        raise ValueError(f"{name} must be a number.")
    if not low <= value <= high:
        raise ValueError(f"{name} must be {low} to {high}.")
    return int(value)


def validate_update(item: WorldItem, next_params: dict) -> dict:
    """Check the mode, sensitivity and volume; the grid checks the channel.

    The switch capability checks Enabled.
    """
    params = {**DEFAULT_PARAMS, **next_params}
    if params["paMode"] not in MODES:
        raise ValueError("Plays to must be channel, this region or named region.")
    if params["paOutside"] not in OUTSIDE_OPTIONS:
        raise ValueError(
            "Outside named regions must be this floor, everywhere or nowhere."
        )
    next_params.update(
        paMode=params["paMode"],
        paChannel=str(params["paChannel"] or "").strip(),
        paRegion=str(params["paRegion"] or "").strip()[:100],
        paOutside=params["paOutside"],
        paSensitivity=_whole(
            params["paSensitivity"],
            "Sensitivity distance",
            MIN_SENSITIVITY,
            MAX_SENSITIVITY,
        ),
        paVolume=_whole(params["paVolume"], "Volume", 0, 100),
    )
    return keep_only_known_params(next_params, PARAM_KEYS)
