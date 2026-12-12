"""Plugin registration for piano item type."""

from __future__ import annotations

from ..plugin_helpers import build_item_module
from ...rules_capability import rules_capability
from ...emitter_capability import emitter_capability
from ...channel_capability import channel_capability
from . import actions, definition, validator
from .audio_sources import audio_sources
from .songs import PIANO_SONGS

ITEM_TYPE_PLUGIN = {
    "datasets": (PIANO_SONGS,),
    "runtime_factory": "create_runtime",
    "type": "piano",
    "audio_sources": audio_sources,
    "order": 30,
    "module": build_item_module(
        definition,
        capabilities=(
            rules_capability(),
            emitter_capability(definition, always_visible=("emitRange",)),
            channel_capability(),
        ),
        validate_update=validator.validate_update,
        use_item=actions.use_item,
    ),
}
