"""Wheel item use actions."""

from __future__ import annotations

import random

from ....choice_list import split_choices
from ....item_types import ItemUseResult
from ....protocol_models.items import WorldItem


def use_item(item: WorldItem, nickname: str) -> ItemUseResult:
    """Spin wheel and produce delayed landed value."""

    spaces_raw = item.params.get("spaces", "")
    if isinstance(spaces_raw, str):
        spaces = split_choices(spaces_raw)
    elif isinstance(spaces_raw, list):
        spaces = [str(token).strip() for token in spaces_raw if str(token).strip()]
    else:
        spaces = []
    if not spaces:
        raise ValueError(
            "wheel spaces must contain at least one comma-delimited value."
        )
    landed = str(random.choice(spaces))  # nosec B311
    return ItemUseResult(
        self_message="",
        others_message="",
        delayed_self_message=landed,
        delayed_others_message=landed,
        result_text=landed,
    )
