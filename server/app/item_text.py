"""Render builder-authored item text with a fixed set of placeholders.

Templates name values as ``{actor}``, ``{item}``, ``{result}`` or, in rules,
``{description}`` and ``{var:name}``. Only names the caller supplies are replaced; anything else,
including format-style expressions, stays exactly as written so builders can
see and fix it.
"""

from __future__ import annotations

import re
from collections.abc import Mapping
from dataclasses import replace

from .item_types import ItemUseResult
from .protocol_models.items import WorldItem

MAX_RENDERED_LENGTH = 500
# Offered from a template field's command menu and inserted at the cursor.
TEMPLATE_VARIABLES: tuple[dict[str, str], ...] = (
    {
        "label": "actor",
        "value": "{actor}",
        "tooltip": "The name of the person who used the item.",
    },
    {"label": "item", "value": "{item}", "tooltip": "This item's name."},
    {
        "label": "result",
        "value": "{result}",
        "tooltip": "The outcome of the use, such as the space a wheel lands on.",
    },
)
_PLACEHOLDER = re.compile(r"\{([a-z]+(?::[A-Za-z][A-Za-z0-9_]*)?)\}")


def render(
    template: str, values: Mapping[str, str], limit: int = MAX_RENDERED_LENGTH
) -> str:
    """Replace known placeholders and leave unknown ones untouched."""
    text = _PLACEHOLDER.sub(
        lambda match: values.get(match.group(1), match.group(0)), template
    )
    return text[:limit]


def present_use(item: WorldItem, actor: str, result: ItemUseResult) -> ItemUseResult:
    """Apply the item's use text templates, when it has them, to a successful use.

    Empty others text keeps the whole use private to the actor, including a
    delayed result.
    """
    params = item.params
    if "useTextSelf" not in params:
        return result
    values = {"actor": actor, "item": item.title, "result": result.result_text or ""}
    others = render(str(params.get("useTextOthers", "")), values)
    delayed = (
        render(str(params.get("resultText", "{result}")), values)
        if result.delayed_self_message is not None
        else None
    )
    return replace(
        result,
        self_message=render(str(params.get("useTextSelf", "")), values),
        others_message=others,
        delayed_self_message=delayed,
        delayed_others_message=(
            delayed if delayed is not None and others.strip() else None
        ),
    )
