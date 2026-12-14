"""Ready-made items in the add-item list, built from existing item types.

Presets come from ``item_presets.json``. Each one names a base type, a title
and params. A test validates every entry against its type, and the grid
revalidates when a player adds one. Imported item templates (``item_templates``)
use the same shape and are applied the same way.
"""

from __future__ import annotations

import json
from pathlib import Path
from typing import Any

from .item_geometry import apply_item_size
from .item_type_handlers import get_item_type_handler
from .item_stacks import set_stackable
from .items.emitter_capability import hydrate_effects
from .protocol_models.items import WorldItem

CATALOG_PATH = Path(__file__).with_name("item_presets.json")


def _load() -> dict[str, dict[str, Any]]:
    presets: dict[str, dict[str, Any]] = {}
    for entry in json.loads(CATALOG_PATH.read_text(encoding="utf-8")):
        if entry["id"] in presets:
            raise ValueError(f"Duplicate item preset: {entry['id']}")
        presets[entry["id"]] = entry
    return dict(sorted(presets.items(), key=lambda pair: pair[1]["label"].casefold()))


ITEM_PRESETS = _load()


def apply_preset(item: WorldItem, preset_id: str) -> None:
    """Give a fresh default item a preset's title and params, or raise ValueError."""
    preset = ITEM_PRESETS.get(preset_id)
    if preset is None or preset["type"] != item.type:
        raise ValueError("Unknown preset.")
    apply_authored(item, preset["title"], preset["params"])


def apply_authored(item: WorldItem, title: str, params: dict[str, Any]) -> None:
    """Give a fresh default item a title and authored params, or raise ValueError.

    Width, depth and height, as the item editor names them, become a footprint
    measured from the item's own position.
    """
    params = dict(params)
    apply_item_size(item, params)
    if "stackable" in params:
        set_stackable(item, params.pop("stackable"))
    if "emitEffects" in params:
        try:
            hydrate_effects(item, params)
        except ValueError as exc:
            raise ValueError("Invalid emitted effect chain.") from exc
        del params["emitEffects"]
    # A complete piano snapshot supplies its own envelope. Changing instrument
    # in the property editor alone would reset it to the instrument defaults.
    if item.type == "piano" and "instrument" in params:
        item.params["instrument"] = params["instrument"]
    item.title = title
    params = {**item.params, **params}
    item.params = get_item_type_handler(item.type).validate_update(item, params)


def preset_offers() -> list[dict[str, str]]:
    """Describe each preset for the add-item list."""
    return [
        {key: preset[key] for key in ("id", "label", "tooltip", "type")}
        for preset in ITEM_PRESETS.values()
    ]
