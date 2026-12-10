"""Matching and counting what a person holds, shared by Holding, Consume and Exchange.

An item matches by Any, a Tag, one specific Item, or its Source: the item a
Create item rule issued it from, which identifies genuine issued objects. A
stack counts as its quantity; an ordinary item as one.
"""

from __future__ import annotations

from collections.abc import Iterable
from typing import Any

from ..protocol_models.items import WorldItem

# Largest count a rule may ask for, compare with or give, well within a stack's capacity.
MAX_COUNT = 1_000_000_000
# The most independent items one Create item or Exchange creates; a stack is one item.
MAX_BATCH = 20


def match_fields(what: str, *, selected: bool = False) -> tuple[dict[str, Any], ...]:
    """The Match, Tag, Item and Source rows; `what` names the items, such as "held"."""
    return (
        {
            "id": "match",
            "label": "Match",
            "tooltip": (
                "Any item, an item with a tag, one specific item, or copies "
                "issued from a source item by Create item."
            )
            + (
                " Selected uses the item picked by Choose in this firing."
                if selected
                else ""
            ),
            "valueType": "list",
            "options": ["any", "tag", "item", "source"]
            + (["selected"] if selected else []),
            "default": "tag",
        },
        {
            "id": "value",
            "label": "Tag",
            "tooltip": f"The tag the {what} item must have.",
            "valueType": "text",
            "maxLength": 128,
            "default": "",
            "visibleWhen": {"match": "tag"},
        },
        {
            "id": "item",
            "label": "Item",
            "tooltip": f"The {what} item. Choose from what you hold and the item list.",
            "valueType": "text",
            "choicesFrom": "items",
            "maxLength": 64,
            "default": "",
            "visibleWhen": {"match": "item"},
        },
        {
            "id": "source",
            "label": "Source",
            "tooltip": (
                "The item Create item copied them from, so only genuine issued "
                "copies count. Choose from what you hold and the item list."
            ),
            "valueType": "text",
            "choicesFrom": "items",
            "maxLength": 64,
            "default": "",
            "visibleWhen": {"match": "source"},
        },
    )


def matches(item: WorldItem, args: dict[str, Any]) -> bool:
    """Whether one item matches a rule's Match settings."""
    match = args.get("match", "tag")
    if match == "any":
        return True
    if match == "item":
        return item.id == args.get("item")
    if match == "source":
        return bool(item.sourceId) and item.sourceId == args.get("source")
    wanted = str(args.get("value", "")).strip().lower()
    tags = {tag.strip() for tag in str(item.params.get("tags", "")).split(",")}
    return wanted in tags


def held_matches(
    items: Iterable[WorldItem], carrier_id: str, args: dict[str, Any]
) -> list[WorldItem]:
    """The items `carrier_id` holds that match."""
    return [i for i in items if i.carrierId == carrier_id and matches(i, args)]


def units(items: Iterable[WorldItem]) -> int:
    """How many units the items hold, counting each stack's quantity."""
    return sum(item.quantity for item in items)


def compare_count(have: int, comparison: str, count: int) -> bool:
    """At least, exactly or at most `count`."""
    if comparison == "exactly":
        return have == count
    if comparison == "at_most":
        return have <= count
    return have >= count


def describe_match(args: dict[str, Any]) -> str:
    """The matched items as a phrase, such as "tag ticket"."""
    return {
        "any": "any item",
        "tag": f"tag {args.get('value', '')}",
        "item": "the chosen item",
        "source": "copies of the chosen source",
        "selected": "the item selected by Choose",
    }.get(args.get("match", "tag"), "the chosen item")
