"""Plugin registration for teleporter item type."""

from __future__ import annotations

from ..plugin_helpers import build_item_module
from ...rules_capability import rules_capability
from ...emitter_capability import emitter_capability
from ...destination_capability import DESTINATION_USE_TEXT, destination_capability
from ...use_text_capability import use_text_capability
from . import definition

ITEM_TYPE_PLUGIN = {
    "type": "teleporter",
    "order": 70,
    "module": build_item_module(
        definition,
        capabilities=(
            destination_capability(),
            rules_capability(),
            use_text_capability(DESTINATION_USE_TEXT),
            emitter_capability(definition),
        ),
    ),
}
