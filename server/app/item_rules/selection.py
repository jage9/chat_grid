"""Choice selection for Pick, Play sound and list variables."""

from __future__ import annotations

from hashlib import sha256
import random
from typing import TYPE_CHECKING

if TYPE_CHECKING:
    from .registry import RuleContext

# Random, Sequential and Shuffle, as Pick and Play sound offer them.
SELECTION_MODES = (
    {
        "id": "random",
        "label": "random",
        "tooltip": "Choose any entry each time. The same entry can repeat.",
    },
    {
        "id": "sequential",
        "label": "sequential",
        "tooltip": "Choose each entry in order, starting over after the last.",
    },
    {
        "id": "shuffle",
        "label": "shuffle",
        "tooltip": "Choose each entry once in random order, then start a new round.",
    },
)


def cycle(index: int, count: int, step: int = 1) -> int:
    """The index `step` places on from `index`, wrapping at either end."""
    return (index + step) % count


def choose(
    ctx: RuleContext, choices: list[str], mode: str, *, playlist_id: str = ""
) -> str:
    """Pick one choice, saving each action's position across firings.

    Each playlist a dynamic action visits has its own place. Changed choices
    start a fresh sequence or round.
    An empty list forgets its place and returns an empty string.
    """
    if mode == "random":
        return random.choice(choices) if choices else ""  # nosec B311
    picks = ctx.item.ruleState.setdefault("picks", {})
    state = picks.setdefault(str(ctx.rule["id"]), {}).setdefault(str(ctx.step), {})
    if playlist_id:
        state = state.setdefault(playlist_id, {})
    if not choices:
        if state:
            state.clear()
            ctx.engine.state_changed()
        return ""
    count = len(choices)
    fingerprint = sha256("\x1f".join(choices).encode()).hexdigest()[:16]
    if state.get("of") != fingerprint:
        state.clear()
        state["of"] = fingerprint
    if mode == "sequential":
        index = state.get("next", 0) % count
        state["next"] = cycle(index, count)
    else:
        left = state.get("left") or random.sample(range(count), count)  # nosec B311
        index = left.pop()
        state["left"] = left
    ctx.engine.state_changed()
    return choices[index]
