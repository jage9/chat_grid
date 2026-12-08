"""Register the sign plugin."""

from __future__ import annotations

from ..plugin_helpers import build_item_module
from ...rules_capability import rules_capability
from ...text_capability import TextPolicy, text_capability
from . import definition

ITEM_TYPE_PLUGIN = {
    "type": "sign",
    "order": 70,
    "module": build_item_module(
        definition,
        capabilities=(
            text_capability(
                "text",
                TextPolicy(
                    maximum=definition.MAX_TEXT_LENGTH,
                    type_error="Sign text must be a string.",
                    length_error=f"Sign text must be {definition.MAX_TEXT_LENGTH} characters or less.",
                ),
                blank_readout="This sign is blank.",
            ),
            rules_capability(),
        ),
    ),
}
