"""Editable use text templates and who hears an item's use messages."""

from __future__ import annotations

from dataclasses import dataclass

from .capabilities import ItemCapability
from ..protocol_models.items import WorldItem

USE_TEXT_SCOPES: tuple[str, ...] = ("nearby", "region", "everyone")
DEFAULT_USE_TEXT_SCOPE = "nearby"
MAX_TEMPLATE_LENGTH = 255
PLACEHOLDER_HELP = "Use {actor} for the user's name, {item} for this item's name and {result} for the outcome."


@dataclass(frozen=True)
class UseText:
    """Default templates a type offers; ``result`` is only for delayed outcomes."""

    actor: str
    others: str
    result: str | None = None


def use_text_capability(defaults: UseText) -> ItemCapability:
    """Own use text fields, starting from the type's current wording."""
    templates = {"useTextSelf": defaults.actor, "useTextOthers": defaults.others}
    if defaults.result is not None:
        templates["resultText"] = defaults.result
    tooltips = {
        "useTextSelf": "What you read when you use this item.",
        "useTextOthers": "What other players read when you use this item. Leave empty to keep uses private.",
        "resultText": "What everyone who hears the use reads when the outcome is announced.",
    }
    labels = {
        "useTextSelf": "Use text (you)",
        "useTextOthers": "Use text (others)",
        "resultText": "Result text",
    }

    def validate(item: WorldItem, params: dict) -> dict:
        accepted: dict[str, object] = {}
        for key, default in templates.items():
            value = params.get(key, item.params.get(key, default))
            if not isinstance(value, str):
                raise ValueError(f"{labels[key]} must be text.")
            if len(value) > MAX_TEMPLATE_LENGTH:
                raise ValueError(
                    f"{labels[key]} must be {MAX_TEMPLATE_LENGTH} characters or less."
                )
            accepted[key] = value
        scope = params.get(
            "useTextScope", item.params.get("useTextScope", DEFAULT_USE_TEXT_SCOPE)
        )
        if scope not in USE_TEXT_SCOPES:
            raise ValueError("Who hears it must be nearby, region or everyone.")
        accepted["useTextScope"] = scope
        return accepted

    metadata: dict[str, dict[str, object]] = {
        key: {
            "valueType": "text",
            "label": labels[key],
            "tooltip": f"{tooltips[key]} {PLACEHOLDER_HELP} Default: {default or 'empty'}",
            "maxLength": MAX_TEMPLATE_LENGTH,
        }
        for key, default in templates.items()
    }
    metadata["useTextScope"] = {
        "valueType": "list",
        "label": "Who hears it",
        "tooltip": "Nearby reaches players within this item's sound range. Region reaches players in the same named region, or nearby players outside any region. Everyone reaches the whole grid.",
        "options": list(USE_TEXT_SCOPES),
    }
    keys = (*templates, "useTextScope")
    return ItemCapability(
        name="use_text",
        defaults={**templates, "useTextScope": DEFAULT_USE_TEXT_SCOPE},
        metadata=metadata,
        editable=keys,
        validate=validate,
    )
