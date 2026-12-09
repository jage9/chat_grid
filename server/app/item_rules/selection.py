"""Cyclic choice selection shared by Pick and list variables' Next and Previous."""

from __future__ import annotations

from hashlib import sha256
import random
from typing import Any


def cycle(index: int, count: int, step: int = 1) -> int:
    """The index `step` places on from `index`, wrapping at either end."""
    return (index + step) % count


def choose(state: dict[str, Any], choices: list[str], mode: str) -> int:
    """Pick the next index in sequential or shuffle order, keeping its place in `state`.

    `state` holds only a fingerprint of the choices, a cursor and the indices
    left in this shuffle round. Different choices start over.
    """
    count = len(choices)
    fingerprint = sha256("\x1f".join(choices).encode()).hexdigest()[:16]
    if state.get("of") != fingerprint:
        state.clear()
        state["of"] = fingerprint
    if mode == "sequential":
        index = state.get("next", 0) % count
        state["next"] = cycle(index, count)
        return index
    left = state.get("left") or random.sample(range(count), count)  # nosec B311
    index = left.pop()
    state["left"] = left
    return index
