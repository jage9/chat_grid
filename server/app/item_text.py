"""Render builder-authored item text with a fixed set of placeholders.

Templates name values as ``{actor}``, ``{item}``, ``{result}`` or, in rules,
``{description}`` and ``{var:name}``. Only names the caller supplies are replaced; anything else,
including format-style expressions, stays exactly as written so builders can
see and fix it. Names match whatever their capitals, so ``{Result}`` and
``{VAR:Score}`` read ``result`` and ``var:score``; an exact match wins when two
names differ only by capitals.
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
_PLACEHOLDER = re.compile(r"\{([A-Za-z]+(?::[A-Za-z][A-Za-z0-9_]*)?)\}")


def is_placeholder(text: str) -> bool:
    """Whether `text` is exactly one placeholder, such as {var:count} or {result}."""
    return _PLACEHOLDER.fullmatch(text.strip()) is not None


def without_placeholders(text: str) -> str:
    """The text as it renders when every placeholder fills with nothing."""
    return _PLACEHOLDER.sub("", text)


def render(
    template: str, values: Mapping[str, str], limit: int = MAX_RENDERED_LENGTH
) -> str:
    """Replace known placeholders and leave unknown ones untouched."""
    folded: dict[str, str] = {}
    for key, value in values.items():
        folded.setdefault(key.casefold(), value)

    def fill(match: re.Match[str]) -> str:
        name = match.group(1)
        found = values.get(name)
        if found is None:
            found = folded.get(name.casefold())
        return match.group(0) if found is None else found

    return _PLACEHOLDER.sub(fill, template)[:limit]
