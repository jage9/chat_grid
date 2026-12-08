"""Triggers caused by a person using the item."""

from __future__ import annotations

from ..registry import RuleKind

KINDS = (
    RuleKind(
        kind="used",
        role="trigger",
        label="Used",
        help="Runs when someone uses this item, after its own use. {result} is the item's outcome.",
        describe=lambda _args: "When used",
    ),
    RuleKind(
        kind="secondary_used",
        role="trigger",
        label="Secondary use",
        help="Runs when someone chooses this item's secondary use.",
        describe=lambda _args: "When secondary use is chosen",
    ),
)
