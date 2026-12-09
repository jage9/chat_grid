"""Stackable items: many identical units, such as tickets, held as one item.

A stack is an ordinary item with a `quantity`. It counts as one carrying slot
and one owned object. Two stacks merge only when nothing a player could tell
apart differs: type, owner, source, title, authored properties, protection,
rule variables and footprint. Merging happens on pickup, Create item and
Hand; Drop and Hand can split off part of a stack as a fresh item.
"""

from __future__ import annotations

from collections.abc import Iterable

from .item_geometry import END_COORDINATES
from .protocol_models.items import WorldItem

# Quantities stay within the integers JSON and browsers represent exactly.
MAX_QUANTITY = 2**53 - 1

STACKABLE_ROW = {
    "valueType": "boolean",
    "label": "Stackable",
    "tooltip": (
        "Hold identical copies of this item, such as tickets, as one item with a "
        "quantity. Copies merge when picked up, handed or created."
    ),
}


def editor_rows(item: WorldItem) -> list[dict]:
    """The Stackable setting, for carryable items."""
    if "carryable" not in item.capabilities:
        return []
    return [{"id": "stackable", "value": item.stackable, "metadata": STACKABLE_ROW}]


def set_stackable(item: WorldItem, on: object) -> None:
    """Turn stacking on or off; a stack must be split down to one first."""
    if not isinstance(on, bool):
        raise ValueError("Choose on or off.")
    if not on and item.quantity > 1:
        raise ValueError("Drop or hand away all but one before turning stacking off.")
    item.stackable = on


def _footprint(item: WorldItem) -> tuple[int | None, ...]:
    origin = (item.x, item.y, item.z)
    return tuple(
        None if getattr(item, field) is None else getattr(item, field) - start
        for field, start in zip(END_COORDINATES, origin)
    )


def compatible(a: WorldItem, b: WorldItem) -> bool:
    """Whether two different items are interchangeable units of one stack."""
    return (
        a.id != b.id
        and a.stackable
        and b.stackable
        and (a.type, a.createdBy, a.sourceId, a.title, a.capabilities)
        == (b.type, b.createdBy, b.sourceId, b.title, b.capabilities)
        and a.params == b.params
        and a.protection == b.protection
        and a.ruleState == b.ruleState
        and _footprint(a) == _footprint(b)
    )


def stack_for(item: WorldItem, held: Iterable[WorldItem]) -> WorldItem | None:
    """The first held stack `item` would merge into, if any."""
    return next((other for other in held if compatible(item, other)), None)


def add_units(stack: WorldItem, count: int) -> None:
    """Grow a stack, refusing a quantity past what can be stored exactly."""
    if stack.quantity + count > MAX_QUANTITY:
        raise ValueError("That stack can't hold any more.")
    stack.quantity += count


def requested_quantity(raw: object, available: int) -> int:
    """Read how many units a player asked for, from 1 to what the stack holds."""
    text = str(raw).strip()
    if not text.isascii() or not text.isdecimal() or not 1 <= int(text) <= available:
        raise ValueError(f"Enter a whole number from 1 to {available}.")
    return int(text)
