"""Keep one playback position on the item for each playlist consumer."""

from __future__ import annotations

import random
from collections.abc import Sequence
from typing import Literal

from .item_rules.selection import choose
from .protocol_models.items import WorldItem
from .sound_sources import PlaylistEntry

SelectionMode = Literal["random", "sequential", "shuffle"]
# Rule and action index, or None for the widget's Use sound.
SelectionKey = tuple[str, str]


def forget_selection(item: WorldItem, key: SelectionKey | None = None) -> bool:
    """Drop an obsolete position without leaving empty memory that would split stacks."""
    memory = item.ruleState
    if key is None:
        return memory.pop("useSound", None) is not None
    rule, step = key
    picks = memory.get("picks", {})
    steps = picks.get(rule, {})
    if steps.pop(step, None) is None:
        return False
    if not steps:
        del picks[rule]
    if not picks:
        del memory["picks"]
    return True


def select_recording(
    item: WorldItem,
    key: SelectionKey | None,
    reference: str,
    entries: Sequence[PlaylistEntry],
    mode: SelectionMode,
) -> tuple[PlaylistEntry | None, bool]:
    """Choose one recording and report whether the item's durable memory changed."""
    if not entries or mode == "random":
        changed = forget_selection(item, key)
        return (random.choice(entries) if entries else None), changed  # nosec B311
    if mode not in ("sequential", "shuffle"):
        raise ValueError("Choose Random, Sequential or Shuffle.")
    if key is None:
        state = item.ruleState.setdefault("useSound", {})
    else:
        rule, step = key
        picks = item.ruleState.setdefault("picks", {})
        state = picks.setdefault(rule, {}).setdefault(step, {})
    if state.get("source") != reference or state.get("mode") != mode:
        state.clear()
    identities = [f"{entry.url}\0{entry.kind}\0{entry.gain!r}" for entry in entries]
    index = choose(state, identities, mode)
    if state.get("next") or state.get("left"):
        state.update(source=reference, mode=mode)
    else:
        # A full round is equivalent to an untouched assignment.
        forget_selection(item, key)
    return entries[index], True
