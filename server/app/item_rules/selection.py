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
    An empty playlist forgets its place and returns an empty string.
    """
    if mode == "random":
        return random.choice(choices) if choices else ""  # nosec B311
    rule_id, step = str(ctx.rule["id"]), str(ctx.step)
    if not choices:
        # Empty memory would make otherwise identical items stack separately.
        picks = ctx.item.ruleState.get("picks", {})
        steps = picks.get(rule_id, {})
        playlists = steps.get(step, {})
        if playlists.pop(playlist_id, None) is not None:
            if not playlists:
                del steps[step]
            if not steps:
                del picks[rule_id]
            if not picks:
                del ctx.item.ruleState["picks"]
            ctx.engine.state_changed()
        return ""
    picks = ctx.item.ruleState.setdefault("picks", {})
    state = picks.setdefault(rule_id, {}).setdefault(step, {})
    if playlist_id:
        state = state.setdefault(playlist_id, {})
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
