"""Clock item use actions."""

from __future__ import annotations


from ....item_types import ItemUseResult
from ....protocol_models.items import WorldItem


def use_item(item: WorldItem, nickname: str) -> ItemUseResult:
    """Read current clock time based on item configuration."""

    return ItemUseResult(
        self_message="",
        others_message="",
    )
