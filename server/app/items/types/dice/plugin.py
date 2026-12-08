"""Plugin registration for dice item type."""

from __future__ import annotations

from ..plugin_helpers import build_item_module
from ...emitter_capability import emitter_capability
from ...use_text_capability import UseText, use_text_capability
from . import actions, definition, validator

ITEM_TYPE_PLUGIN = {
    "type": "dice",
    "order": 20,
    "module": build_item_module(
        definition,
        capabilities=(
            emitter_capability(definition),
            use_text_capability(
                UseText(
                    "You rolled {item}: {result}.", "{actor} rolled {item}: {result}."
                )
            ),
        ),
        validate_update=validator.validate_update,
        use_item=actions.use_item,
    ),
}
