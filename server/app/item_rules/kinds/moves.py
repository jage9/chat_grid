"""Move existing item identities with rule-authored source and destination fields."""

from __future__ import annotations

from ..holdings import MAX_COUNT
from ..registry import Args, RuleContext, RuleKind
from ..targets import item_reference_fields

DESTINATIONS = {
    "actor_inventory": "the actor's inventory",
    "selected_inventory": "the selected user's inventory",
    "actor_square": "the actor's square",
    "item_square": "this item's square",
    "container": "a container",
}


async def _move_item(ctx: RuleContext, args: Args) -> str | None:
    from ...item_rule_moves import move_rule_item

    return await move_rule_item(ctx, args)


def _describe(args: Args) -> str:
    source = (
        "the selected item" if args["source_from"] == "selected" else "a fixed item"
    )
    count = f"{args['quantity']} of " if args["quantity"] else ""
    return f"move {count}{source} to {DESTINATIONS[args['destination']]}"


KINDS = (
    RuleKind(
        kind="move_item",
        role="action",
        label="Move item",
        help=(
            "Move an existing item between the grid, inventory and a container. "
            "The item keeps its owner and settings. Use Choose to select a source, recipient or container."
        ),
        stops_rule=True,
        fields=(
            *item_reference_fields("source", "Source", "The existing item to move."),
            {
                "id": "destination",
                "label": "Destination",
                "tooltip": "Where to move the item. A selected user must still be eligible to receive it.",
                "valueType": "list",
                "options": [
                    {"id": key, "label": label[0].upper() + label[1:]}
                    for key, label in DESTINATIONS.items()
                ],
                "default": "actor_inventory",
            },
            *(
                {
                    **field,
                    "visibleWhen": {
                        **field.get("visibleWhen", {}),
                        "destination": "container",
                    },
                }
                for field in item_reference_fields(
                    "target", "Container", "The item that will contain the moved item."
                )
            ),
            {
                "id": "quantity",
                "label": "Quantity",
                "tooltip": "Set zero to move the whole item or stack. Other values count stack units.",
                "valueType": "number",
                "range": {"min": 0, "max": MAX_COUNT, "step": 1},
                "default": 0,
            },
        ),
        describe=_describe,
        run=_move_item,
    ),
)
