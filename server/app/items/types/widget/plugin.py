"""Plugin registration for widget item type."""

from __future__ import annotations

from ..plugin_helpers import build_item_module
from ...switch_capability import switch_capability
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
        ),
        validate_update=validator.validate_update,
        project_display=geometry.project_display,
    ),
}
