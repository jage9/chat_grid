"""Plugin registration for piano item type."""

from __future__ import annotations

from ..plugin_helpers import build_item_module
from . import actions, definition, validator
from .audio_sources import audio_sources

ITEM_TYPE_PLUGIN = {
    "type": "piano",
    "audio_sources": audio_sources,
    "order": 30,
    "module": build_item_module(
        definition,
        validate_update=validator.validate_update,
        use_item=actions.use_item,
        always_visible_emit_keys=("emitRange",),
    ),
}
