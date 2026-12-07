"""Plugin registration for piano item type."""

from __future__ import annotations

from ..plugin_helpers import build_item_module
from ...emitter_capability import emitter_capability
from . import actions, definition, validator

ITEM_TYPE_PLUGIN = {
    "runtime_factory": "create_runtime",
    "type": "piano",
    "order": 30,
    "module": build_item_module(
        definition,
        capabilities=(emitter_capability(definition, always_visible=("emitRange",)),),
        validate_update=validator.validate_update,
        use_item=actions.use_item,
    ),
}
