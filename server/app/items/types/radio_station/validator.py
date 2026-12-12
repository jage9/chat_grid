"""Radio item validation/normalization."""

from __future__ import annotations

from collections.abc import Mapping
from typing import Any, TYPE_CHECKING
from ...emitter_capability import hydrate_effects, normalize_pa_send

if TYPE_CHECKING:
    from ....platform_service import PlatformService

from ....network_security import validate_media_reference
from ....protocol_models.items import WorldItem
from ...sound_policy import enforce_max_length, normalize_sound_reference
from ...helpers import keep_only_known_params
from .definition import CHANNEL_OPTIONS, PARAM_KEYS


def hydrate(
    item: WorldItem, raw: Mapping[str, Any], geometry: PlatformService | None
) -> None:
    """Validate authored radio effect stages on a staged item."""
    hydrate_effects(item, raw)


def validate_update(item: WorldItem, next_params: dict) -> dict:
    """Validate and normalize radio params."""

    reference = enforce_max_length(
        normalize_sound_reference(next_params.get("emitSound", "")),
        max_length=2048,
        field_name="emitSound",
    )
    if reference != item.params.get("emitSound") and reference.startswith(
        ("https:", "http:")
    ):
        reference = validate_media_reference(reference, field_name="emitSound")
    next_params["emitSound"] = reference
    next_params["paChannel"] = normalize_pa_send(item.params, next_params)

    try:
        media_volume = int(next_params.get("emitVolume", 50))
    except (TypeError, ValueError) as exc:
        raise ValueError("emitVolume must be a number.") from exc
    if not (0 <= media_volume <= 100):
        raise ValueError("emitVolume must be between 0 and 100.")
    next_params["emitVolume"] = media_volume

    channel = str(next_params.get("mediaChannel", "stereo")).strip().lower()
    if channel not in CHANNEL_OPTIONS:
        raise ValueError("mediaChannel must be one of stereo, mono, left, right.")
    next_params["mediaChannel"] = channel

    # Read-only metadata fields are server-managed and cannot be client-edited.
    next_params["stationName"] = str(item.params.get("stationName", "")).strip()[:160]
    next_params["nowPlaying"] = str(item.params.get("nowPlaying", "")).strip()[:200]

    try:
        facing = float(next_params.get("facing", item.params.get("facing", 0)))
    except (TypeError, ValueError) as exc:
        raise ValueError("facing must be a number between 0 and 360.") from exc
    if not (0 <= facing <= 360):
        raise ValueError("facing must be between 0 and 360.")
    next_params["facing"] = int(round(facing))

    try:
        emit_range = int(next_params.get("emitRange", item.params.get("emitRange", 10)))
    except (TypeError, ValueError) as exc:
        raise ValueError("emitRange must be an integer between 5 and 20.") from exc
    if not (5 <= emit_range <= 20):
        raise ValueError("emitRange must be between 5 and 20.")
    next_params["emitRange"] = emit_range
    return keep_only_known_params(next_params, PARAM_KEYS)
