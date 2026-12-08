"""Register the shared whiteboard item."""

from ..plugin_helpers import build_item_module
from ...rules_capability import rules_capability
from ...interaction_capability import interaction_capability
from . import actions, definition, validator

ITEM_TYPE_PLUGIN = {
    "type": "whiteboard",
    "order": 90,
    "module": build_item_module(
        definition,
        validate_update=validator.validate_update,
        capabilities=(
            interaction_capability(actions.interact, primary="read", secondary="write"),
            rules_capability(),
        ),
    ),
}
