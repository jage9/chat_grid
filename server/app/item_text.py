"""Render builder-authored item text with a fixed set of placeholders.

Templates name values as ``{actor}``, ``{item}``, ``{result}`` or, in rules,
``{description}`` and ``{var:name}``. Only names the caller supplies are replaced; anything else,
including format-style expressions, stays exactly as written so builders can
see and fix it.
"""

from __future__ import annotations

import re
from collections.abc import Mapping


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


def is_placeholder(text: str) -> bool:
    """Whether `text` is exactly one placeholder, such as {var:count} or {result}."""
    return _PLACEHOLDER.fullmatch(text.strip()) is not None


def render(
    template: str, values: Mapping[str, str], limit: int = MAX_RENDERED_LENGTH
) -> str:
    """Replace known placeholders and leave unknown ones untouched."""
    text = _PLACEHOLDER.sub(
        lambda match: values.get(match.group(1), match.group(0)), template
    )
    return text[:limit]
