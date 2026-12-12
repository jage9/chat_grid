"""Choose one eligible playlist entry for each grid-side one-shot consumer."""

from __future__ import annotations

from collections import OrderedDict
from collections.abc import Hashable, Sequence
import random
from typing import Any, Literal

from .item_rules.selection import choose
from .sound_sources import PlaylistEntry

SelectionMode = Literal["random", "sequential", "shuffle"]
SelectionKey = tuple[Hashable, ...]
MAX_SELECTIONS = 10_000


class OneShotSelections:
    """Track bounded, independent sequential and shuffle state per consumer."""

    def __init__(self) -> None:
        """Start with no remembered selections."""
        self._states: OrderedDict[
            SelectionKey, tuple[SelectionMode, dict[str, Any]]
        ] = OrderedDict()

    def choose(
        self,
        key: SelectionKey,
        entries: Sequence[PlaylistEntry],
        mode: SelectionMode = "random",
    ) -> PlaylistEntry:
        """Return one entry and advance only this consumer's requested mode."""
        if not entries:
            raise ValueError("This playlist has no available recordings.")
        if mode not in ("random", "sequential", "shuffle"):
            raise ValueError("Choose Random, Sequential or Shuffle.")
        if mode == "random":
            self._states.pop(key, None)
            return random.choice(entries)  # nosec B311

        choices = [_entry_identity(entry) for entry in entries]
        prior = self._states.get(key)
        state = prior[1] if prior is not None and prior[0] == mode else {}
        index = choose(state, choices, mode)
        self._states[key] = (mode, state)
        self._states.move_to_end(key)
        while len(self._states) > MAX_SELECTIONS:
            self._states.popitem(last=False)

        return entries[index]

    def reset(self, key: SelectionKey) -> None:
        """Forget one consumer's order after its assignment or memory reset."""
        self._states.pop(key, None)

    def reset_prefix(self, prefix: SelectionKey) -> None:
        """Forget consumers below one item or action prefix."""
        for key in tuple(self._states):
            if key[: len(prefix)] == prefix:
                self._states.pop(key, None)


def _entry_identity(entry: PlaylistEntry) -> str:
    """Fingerprint ordered source identity and gain without retaining audio state."""
    return f"{entry.url}\0{entry.kind}\0{entry.gain!r}"
