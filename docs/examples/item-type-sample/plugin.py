"""Counter plugin registration sample."""

from __future__ import annotations

from ..plugin_helpers import build_item_module
from ...emitter_capability import emitter_capability
from ...switch_capability import switch_capability
from . import actions, definition, validator

ITEM_TYPE_PLUGIN = {
    "runtime_factory": "create_runtime",
    "type": "counter",
    "order": 25,
    "module": build_item_module(
        definition,
        capabilities=(emitter_capability(definition), switch_capability()),
        override_actions=("use_item",),
        validate_update=validator.validate_update,
        use_item=actions.use_item,
    ),
}
