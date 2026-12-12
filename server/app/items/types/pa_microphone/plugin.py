"""Plugin registration for the PA microphone item type."""

from __future__ import annotations

from ..plugin_helpers import build_item_module
from ...rules_capability import rules_capability
from ...switch_capability import switch_capability
from . import definition, validator

ITEM_TYPE_PLUGIN = {
    "type": "pa_microphone",
    "order": 50,
    "module": build_item_module(
        definition,
        # Using it changes nothing itself; its switch rule flips Enabled.
        capabilities=(switch_capability(invalid="reject"), rules_capability()),
        validate_update=validator.validate_update,
    ),
}
