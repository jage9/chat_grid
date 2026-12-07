"""Per-item-type handler registry."""

from __future__ import annotations

import re
from .item_catalog import ItemType
from .items.registry import ITEM_MODULES, ItemModule
from .items.capabilities import validate_sync_callback
from .item_types import ItemTypeHandler, LegacySoundLink


def _legacy_sound_link(module: ItemModule) -> LegacySoundLink | None:
    link = getattr(module, "LEGACY_SOUND_LINK", None)
    if link is None:
        return None
    if (
        not isinstance(link, LegacySoundLink)
        or not isinstance(link.parameter, str)
        or link.parameter not in module.DEFAULT_PARAMS
    ):
        raise ValueError("LEGACY_SOUND_LINK must describe a registered item parameter.")
    if not isinstance(link.id_prefix, str) or not re.fullmatch(
        r"[a-z0-9][a-z0-9_-]{0,62}", link.id_prefix
    ):
        raise ValueError("Invalid legacy sound resource ID prefix.")
    validate_sync_callback(link.title, 1, "legacy sound title")
    return link


ITEM_TYPE_HANDLERS: dict[ItemType, ItemTypeHandler] = {
    item_type: ItemTypeHandler(
        validate_update=module.validate_update,
        use=module.use_item,
        project_display=getattr(module, "project_display", None),
        interact=getattr(module, "interact", None),
        secondary_use=getattr(module, "secondary_use_item", None),
        hydrate=getattr(module, "hydrate", None),
        hydrate_placement=getattr(module, "hydrate_placement", None),
        occupied_elevations=getattr(module, "occupied_elevations", None),
        variable_bounds=getattr(module, "VARIABLE_BOUNDS", False),
        inspect_properties=getattr(module, "INSPECT_PROPERTIES", ()),
        legacy_sound_link=_legacy_sound_link(module),
    )
    for item_type, module in ITEM_MODULES.items()
}


def get_item_type_handler(item_type: ItemType) -> ItemTypeHandler:
    """Resolve item-type handler from registry."""

    return ITEM_TYPE_HANDLERS[item_type]
