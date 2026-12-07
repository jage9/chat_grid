"""Plugin registration for the elevator item type."""

from __future__ import annotations

from ..plugin_helpers import build_item_module
from ...emitter_capability import emitter_capability
from . import actions, definition, validator
from .audio_sources import audio_sources

ITEM_TYPE_PLUGIN = {
    "runtime_factory": "create_runtime",
    "type": "elevator",
    "audio_sources": audio_sources,
    "order": 35,
    "module": build_item_module(
        definition,
        capabilities=(emitter_capability(definition),),
        validate_update=validator.validate_update,
        hydrate_placement=validator.hydrate_placement,
        occupied_elevations=validator.occupied_elevations,
        use_item=actions.use_item,
        secondary_use_item=actions.secondary_use_item,
    ),
}
