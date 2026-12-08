"""Shared enabled state and on/off action for configurable items."""

from __future__ import annotations

from typing import Literal

from .capabilities import ItemCapability, CapabilityActions
from .helpers import parse_bool_like_or_none
from ..item_types import ItemUseResult
from ..protocol_models.items import WorldItem


def switch_capability(
    *, invalid: Literal["default", "reject"] = "default"
) -> ItemCapability:
    """Reuse switch behavior with an explicit policy for existing saved bool values.

    A use changes nothing itself; the item's rules decide what it does, such
    as a Switch rule that flips `enabled`.
    """
    if invalid not in {"default", "reject"}:
        raise ValueError("Unknown switch validation policy.")

    def validate(item: WorldItem, next_params: dict) -> dict:
        enabled = parse_bool_like_or_none(
            next_params.get("enabled", item.params.get("enabled", True))
        )
        if enabled is None:
            if invalid == "reject":
                raise ValueError("enabled must be true/false or on/off.")
            enabled = True
        return {"enabled": enabled}

    return ItemCapability(
        name="switch",
        params=("enabled",),
        defaults={"enabled": True},
        metadata={
            "enabled": {
                "label": "Enabled",
                "valueType": "boolean",
                "tooltip": "Turn this item on or off.",
            }
        },
        editable=("enabled",),
        validate=validate,
        actions=CapabilityActions(use_item=quiet_use),
    )


def quiet_use(_item: WorldItem, _nickname: str) -> ItemUseResult:
    """Accept a use without changing the item, leaving its rules to respond."""
    return ItemUseResult(self_message="", others_message="", result_text="")
