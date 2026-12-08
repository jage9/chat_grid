"""Ready-made items in the add-item list, built from existing item types.

Presets come from ``item_presets.json``. Each one names a base type, a title
and params. A test validates every entry against its type, and the grid
revalidates when a player adds one.
"""

from __future__ import annotations

import json
from pathlib import Path
from typing import Any

from .item_type_handlers import get_item_type_handler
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
    item.title = preset["title"]
    params = {**item.params, **preset["params"]}
    item.params = get_item_type_handler(item.type).validate_update(item, params)


def preset_offers() -> list[dict[str, str]]:
    """Describe each preset for the add-item list."""
    return [
        {key: preset[key] for key in ("id", "label", "tooltip", "type")}
        for preset in ITEM_PRESETS.values()
    ]
