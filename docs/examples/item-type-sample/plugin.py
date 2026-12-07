"""Counter plugin registration sample."""

from __future__ import annotations

from ..plugin_helpers import build_item_module
from ...emitter_capability import emitter_capability
from ...switch_capability import switch_capability
from ...text_capability import TextPolicy, text_capability
from ...interaction_capability import interaction_capability
from . import actions, definition, validator

ITEM_TYPE_PLUGIN = {
    "runtime_factory": "create_runtime",
    "type": "counter",
    "order": 25,
    "module": build_item_module(
        definition,
        capabilities=(
            emitter_capability(definition),
            switch_capability(),
            text_capability(
                "note",
                TextPolicy(
                    maximum=255,
                    type_error="Counter note must be text.",
                    length_error="Counter notes can have up to 255 characters.",
                ),
            ),
            interaction_capability(actions.interact, secondary="read"),
        ),
        override_actions=("use_item",),
        validate_update=validator.validate_update,
        use_item=actions.use_item,
    ),
}
