"""Dice item use actions."""

from __future__ import annotations

import random

from ....item_types import ItemUseResult
from ....protocol_models.items import WorldItem


def use_item(item: WorldItem, nickname: str) -> ItemUseResult:
    """Roll dice; {result} is the values, plus the total for several dice."""

    try:
        sides = max(1, min(100, int(item.params.get("sides", 6))))
        number = max(1, min(100, int(item.params.get("number", 2))))
    except (TypeError, ValueError):
        sides = 6
        number = 2
    rolls = [random.randint(1, sides) for _ in range(number)]  # nosec B311
    total = sum(rolls)
    rolls_text = ", ".join(str(value) for value in rolls)
    return ItemUseResult(
        self_message="",
        others_message="",
        result_text=rolls_text if number == 1 else f"{rolls_text} (total {total})",
    )
