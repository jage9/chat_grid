"""Shared mechanics for server-driven ordered lists: effects, elevator stops and rules.

Each editor keeps its own labels, fields, limits and persistence; this module
owns only what they all do the same way: reading an entry index from a page or
request, which moves an entry allows, moving it one place, and the relative
actions a numeric row offers.
"""

from __future__ import annotations

from collections.abc import Iterable
from typing import TypeVar

T = TypeVar("T")

# Every ordered list moves an entry up (earlier) or down (later), and nothing else.
STEPS = {"up": -1, "down": 1}
MOVE_LABELS = {"up": "Move up", "down": "Move down"}
CANNOT_MOVE = "It cannot move further."


def entry_index(key: object, count: int, missing: str) -> int:
    """Read a list index sent by a client, refusing anything not in the list."""
    text = str(key)
    if not text.isascii() or not text.isdecimal() or int(text) >= count:
        raise ValueError(missing)
    return int(text)


def can_move(index: int, count: int) -> tuple[str, ...]:
    """The moves the entry at `index` allows: up unless first, down unless last."""
    return (
        *(("up",) if index else ()),
        *(("down",) if index + 1 < count else ()),
    )


def move_controls(
    index: int, count: int, up: str, down: str
) -> list[tuple[str, str, str]]:
    """The allowed moves as (id, label, tooltip), with each editor's own tooltips."""
    tooltips = {"up": up, "down": down}
    return [(d, MOVE_LABELS[d], tooltips[d]) for d in can_move(index, count)]


def move(
    entries: list[T], index: int, direction: str, refusal: str = CANNOT_MOVE
) -> int:
    """Move one entry a place up or down in place and return its new index.

    An unknown direction is refused rather than guessed.
    """
    if direction not in STEPS:
        raise ValueError("Choose whether to move it up or down.")
    target = index + STEPS[direction]
    if not 0 <= target < len(entries):
        raise ValueError(refusal)
    entries.insert(target, entries.pop(index))
    return target


def number_actions(key: str) -> dict[str, str]:
    """The typed and relative actions of one numeric row, named `<key>:<operation>`."""
    return {
        "edit": f"{key}:set",
        "left": f"{key}:previous",
        "right": f"{key}:next",
        "pageUp": f"{key}:pageUp",
        "pageDown": f"{key}:pageDown",
    }


def entry_actions(
    index: int, count: int, page: str, controls: Iterable[tuple[str, str, str]]
) -> list[dict[str, str]]:
    """Context actions for one entry, leaving out moves past either end.

    `controls` are (id, label, tooltip) in menu order; each sends its id as the
    action on the entry's own page.
    """
    allowed = can_move(index, count)
    return [
        dict(id=action, label=label, tooltip=tooltip, page=page, action=action)
        for action, label, tooltip in controls
        if action not in STEPS or action in allowed
    ]
