"""Plugin registration for teleporter item type."""

from __future__ import annotations

from ..plugin_helpers import build_item_module
from ...emitter_capability import emitter_capability
from ...destination_capability import destination_capability
from . import definition

ITEM_TYPE_PLUGIN = {
    "type": "teleporter",
    "order": 70,
    "module": build_item_module(
        definition,
        capabilities=(destination_capability(), emitter_capability(definition)),
    ),
}
