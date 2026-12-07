"""Shared enabled state and on/off action for configurable items."""

from __future__ import annotations

from typing import Literal

from .capabilities import ItemCapability, CapabilityActions
from .helpers import parse_bool_like_or_none, toggle_bool_param
from ..item_types import ItemUseResult
from ..protocol_models.items import WorldItem


def switch_capability(
    *, invalid: Literal["default", "reject"] = "default"
) -> ItemCapability:
    """Reuse switch behavior with an explicit policy for existing saved bool values."""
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
                "valueType": "boolean",
                "tooltip": "Turn this item on or off.",
            }
        },
        editable=("enabled",),
        validate=validate,
        actions=CapabilityActions(use_item=toggle_enabled),
    )


def toggle_enabled(item: WorldItem, nickname: str) -> ItemUseResult:
    """Toggle the same accepted state and feedback for every switch-capable item."""
    next_enabled = toggle_bool_param(item.params, "enabled", default=True)
    state_text = "on" if next_enabled else "off"
    return ItemUseResult(
        self_message=f"You turn {state_text} {item.title}.",
        others_message=f"{nickname} turns {state_text} {item.title}.",
        updated_params={**item.params, "enabled": next_enabled},
    )
