"""Stackable items: many identical units, such as tickets, held as one item.

A stack is an ordinary item with a `quantity`. It counts as one carrying slot
and one owned object. Two stacks merge only when nothing a player could tell
apart differs: type, owner, source, title, authored properties, protection,
rule variables and footprint. Merging happens on pickup, Create item and
Hand; Drop and Hand can split off part of a stack as a fresh item.
"""

from __future__ import annotations

from collections.abc import Callable, Iterable

from .item_catalog import get_item_definition
from .item_geometry import END_COORDINATES
from .protocol_models.items import MAX_QUANTITY, WorldItem

__all__ = ["MAX_QUANTITY"]

STACKABLE_ROW = {
    "valueType": "boolean",
    "label": "Stackable",
    "tooltip": (
        "Hold identical copies of this item, such as tickets, as one item with a "
        "quantity. Copies merge when picked up, handed or created."
    ),
}


def type_stacks(item: WorldItem) -> bool:
    """Whether items of this type can be stack units: carryable, owning no resource."""
    return "carryable" in item.capabilities and get_item_definition(item.type).stackable


def editor_rows(item: WorldItem) -> list[dict]:
    """The Stackable setting, for types that can stack."""
    if not type_stacks(item):
        return []
    return [{"id": "stackable", "value": item.stackable, "metadata": STACKABLE_ROW}]


def set_stackable(item: WorldItem, on: object) -> None:
    """Turn stacking on or off; a stack must be split down to one first."""
    if not isinstance(on, bool):
        raise ValueError("Choose on or off.")
    if on and not type_stacks(item):
        raise ValueError("This kind of item can't be stacked.")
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

    def authority(item: WorldItem) -> tuple[str, str] | None:
        grant = item.copyAuthority
        if grant is None:
            return None
        # A root's authority follows that root identity. Fresh stack roots can
        # merge when both grants have the same issuer; scoped child authority
        # must continue to point at the same enclosing copied tree.
        return (
            ("self", grant.authorId)
            if grant.rootId == item.id
            else (
                grant.rootId,
                grant.authorId,
            )
        )

    return (
        a.id != b.id
        and a.stackable
        and b.stackable
        and type_stacks(a)
        and (a.type, a.createdBy, a.sourceId, a.title, a.capabilities)
        == (b.type, b.createdBy, b.sourceId, b.title, b.capabilities)
        and a.definitionId == b.definitionId
        and authority(a) == authority(b)
        and a.params == b.params
        and a.protection == b.protection
        and a.ruleState == b.ruleState
        and _footprint(a) == _footprint(b)
    )


def stack_for(
    item: WorldItem,
    held: Iterable[WorldItem],
    count: int,
    quantity: Callable[[WorldItem], int] = lambda stack: stack.quantity,
) -> WorldItem | None:
    """The first held stack `item` would merge into that has room for `count` more.

    `quantity` reads a stack's current quantity, such as one a plan has changed.
    """
    return next(
        (
            other
            for other in held
            if compatible(item, other) and quantity(other) + count <= MAX_QUANTITY
        ),
        None,
    )


def requested_quantity(raw: object, available: int) -> int:
    """Read how many units a player asked for, from 1 to what the stack holds."""
    text = str(raw).strip()
    if not text.isascii() or not text.isdecimal() or not 1 <= int(text) <= available:
        raise ValueError(f"Enter a whole number from 1 to {available}.")
    return int(text)
