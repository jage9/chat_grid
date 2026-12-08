"""Plugin registration for radio_station item type."""

from __future__ import annotations

from ..plugin_helpers import build_item_module
from ...rules_capability import rules_capability
from ...switch_capability import SWITCH_USE_TEXT, switch_capability
from ...use_text_capability import use_text_capability
from ...playback_capability import playback_capability
from ...timed_capability import timed_capability
from . import actions, definition, validator

ITEM_TYPE_PLUGIN = {
    "runtime_factory": "create_runtime",
    "type": "radio_station",
    "order": 40,
    "module": build_item_module(
        definition,
        capabilities=(
            switch_capability(invalid="reject"),
            playback_capability(),
            timed_capability(),
            rules_capability(),
            use_text_capability(SWITCH_USE_TEXT, scope="everyone"),
        ),
        validate_update=validator.validate_update,
        hydrate=validator.hydrate,
        secondary_use_item=actions.secondary_use_item,
    ),
}
