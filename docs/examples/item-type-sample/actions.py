"""Counter item use actions."""

from __future__ import annotations


from ....item_types import ItemUseResult, ItemInteractionResult
from ....models import WorldItem, ItemInteractionAction, ItemInteractionView


def use_item(item: WorldItem, nickname: str) -> ItemUseResult:
    """Increment counter and return messages plus updated params."""

    next_value = int(item.params.get("value", 0)) + 1
    return ItemUseResult(
        self_message=f"{item.title}: {next_value}",
        others_message=f"{nickname} uses {item.title}: {next_value}",
        updated_params={**item.params, "value": next_value},
    )


def interact(
    item: WorldItem, action: ItemInteractionAction, value: str | None
) -> ItemInteractionResult:
    """Read a composed text field without adding another central dispatcher."""
    if action.id != "read":
        raise ValueError("Unknown counter interaction.")
    return ItemInteractionResult(
        ItemInteractionView(
            id="counter",
            kind="list",
            title=item.title,
            message=f"Counter value {item.params.get('value', 0)}. {item.params.get('note', '')}".strip(),
        )
    )
