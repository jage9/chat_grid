"""Plugin registration for wheel item type."""

from __future__ import annotations

from ..plugin_helpers import build_item_module
from ...rules_capability import rules_capability
from ...emitter_capability import emitter_capability
from ...use_text_capability import UseText, use_text_capability
from . import actions, definition, validator

ITEM_TYPE_PLUGIN = {
    "runtime_factory": "create_runtime",
    "type": "wheel",
    "order": 50,
    "module": build_item_module(
        definition,
        capabilities=(
            rules_capability(),
            use_text_capability(
                UseText("You spin {item}.", "{actor} spins {item}.", "{result}")
            ),
            emitter_capability(definition),
        ),
        validate_update=validator.validate_update,
        use_item=actions.use_item,
    ),
}
