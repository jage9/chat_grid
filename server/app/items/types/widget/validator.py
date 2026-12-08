"""Widget item validation/normalization."""

from __future__ import annotations

from ....protocol_models.items import WorldItem
from ...helpers import keep_only_known_params
from ...sound_policy import enforce_max_length, normalize_sound_reference
from .definition import MAX_USE_COOLDOWN_MS, PARAM_KEYS, USE_COOLDOWN_MS


def validate_update(item: WorldItem, next_params: dict) -> dict:
    """Validate and normalize widget params."""

    next_params["useSound"] = enforce_max_length(
        normalize_sound_reference(
            next_params.get("useSound", item.params.get("useSound", ""))
        ),
        max_length=2048,
        field_name="useSound",
    )
    cooldown = next_params.get(
        "useCooldownMs", item.params.get("useCooldownMs", USE_COOLDOWN_MS)
    )
    if (
        isinstance(cooldown, bool)
        or not isinstance(cooldown, (int, float))
        or not 0 <= cooldown <= MAX_USE_COOLDOWN_MS
    ):
        raise ValueError(
            f"Use cooldown must be 0 to {MAX_USE_COOLDOWN_MS} milliseconds."
        )
    next_params["useCooldownMs"] = int(cooldown)
    return keep_only_known_params(next_params, PARAM_KEYS)
