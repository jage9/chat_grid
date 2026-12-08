"""Shared enabled state and on/off action for configurable items."""

from __future__ import annotations

from typing import Literal

from .capabilities import ItemCapability, CapabilityActions
from .use_text_capability import UseText
from .helpers import parse_bool_like_or_none, toggle_bool_param
from ..item_types import ItemUseResult
from ..protocol_models.items import WorldItem


def switch_capability(
    *, invalid: Literal["default", "reject"] = "default", toggle_on_use: bool = True
) -> ItemCapability:
    """Reuse switch behavior with an explicit policy for existing saved bool values.

    With `toggle_on_use` off, a use changes nothing itself; the item's rules
    decide what it does, as a widget's starting Switch rule does.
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
                "valueType": "boolean",
                "tooltip": "Turn this item on or off.",
            }
        },
        editable=("enabled",),
        validate=validate,
        actions=CapabilityActions(
            use_item=toggle_enabled if toggle_on_use else quiet_use
        ),
    )


SWITCH_USE_TEXT = UseText("You turn {result} {item}.", "{actor} turns {result} {item}.")


def toggle_enabled(item: WorldItem, nickname: str) -> ItemUseResult:
    """Toggle the same accepted state for every switch-capable item; {result} is on or off."""
    next_enabled = toggle_bool_param(item.params, "enabled", default=True)
    return ItemUseResult(
        self_message="",
        others_message="",
        updated_params={**item.params, "enabled": next_enabled},
        result_text="on" if next_enabled else "off",
    )


def quiet_use(_item: WorldItem, _nickname: str) -> ItemUseResult:
    """Accept a use without changing the item, leaving its rules to respond."""
    return ItemUseResult(self_message="", others_message="", result_text="")
