"""Plugin registration for widget item type."""

from __future__ import annotations

from ..plugin_helpers import build_item_module
from ...rules_capability import rules_capability
from ...switch_capability import SWITCH_USE_TEXT, switch_capability
from ...use_text_capability import use_text_capability
from ...emitter_capability import emitter_capability
from . import definition, validator, geometry

ITEM_TYPE_PLUGIN = {
    "type": "widget",
    "order": 60,
    "module": build_item_module(
        definition,
        capabilities=(
            emitter_capability(definition, always_visible=("emitRange",)),
            switch_capability(),
            use_text_capability(SWITCH_USE_TEXT),
            rules_capability(),
        ),
        validate_update=validator.validate_update,
        project_display=geometry.project_display,
    ),
}
