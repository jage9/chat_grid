"""Widget item validation/normalization."""

from __future__ import annotations

from ....protocol_models.items import WorldItem
from ...helpers import keep_only_known_params
from ...sound_policy import enforce_max_length, normalize_sound_reference
from .definition import PARAM_KEYS


def validate_update(item: WorldItem, next_params: dict) -> dict:
    """Validate and normalize widget params."""

    next_params["useSound"] = enforce_max_length(
        normalize_sound_reference(
            next_params.get("useSound", item.params.get("useSound", ""))
        ),
        max_length=2048,
        field_name="useSound",
    )
    switch = next_params.get("switchOnUse", item.params.get("switchOnUse", True))
    if not isinstance(switch, bool):
        raise ValueError("Switch when used must be on or off.")
    next_params["switchOnUse"] = switch
    return keep_only_known_params(next_params, PARAM_KEYS)
