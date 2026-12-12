"""Plugin registration for clock item type."""

from __future__ import annotations

from ..plugin_helpers import build_item_module
from ...rules_capability import rules_capability
from ...emitter_capability import emitter_capability
from ...channel_capability import channel_capability
from ...timed_capability import timed_capability
from . import actions, definition, validator

ITEM_TYPE_PLUGIN = {
    "runtime_factory": "create_runtime",
    "type": "clock",
    "order": 10,
    "module": build_item_module(
        definition,
        capabilities=(
            rules_capability(),
            emitter_capability(definition),
            channel_capability(),
            timed_capability(),
        ),
        validate_update=validator.validate_update,
        use_item=actions.use_item,
    ),
}
