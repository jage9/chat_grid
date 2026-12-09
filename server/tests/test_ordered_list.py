"""The ordered-list mechanics effects, elevator stops and rules share, tested once."""

import pytest

from app.ordered_list import (
    can_move,
    entry_actions,
    entry_index,
    move,
    move_controls,
    number_actions,
)


def test_indexes_moves_and_offered_actions():
    assert entry_index("2", 3, "Gone.") == 2
    for bad in ("3", "-1", "x", "١"):
        with pytest.raises(ValueError, match="Gone."):
            entry_index(bad, 3, "Gone.")

    assert can_move(0, 1) == ()
    assert can_move(0, 3) == ("down",) and can_move(2, 3) == ("up",)
    assert move_controls(1, 3, "u", "d") == [
        ("up", "Move up", "u"),
        ("down", "Move down", "d"),
    ]
    assert move_controls(0, 1, "u", "d") == []
    entries = ["a", "b", "c"]
    assert move(entries, 2, "up") == 1 and entries == ["a", "c", "b"]
    assert move(entries, 0, "down") == 1 and entries == ["c", "a", "b"]
    with pytest.raises(ValueError, match="It cannot move further."):
        move(entries, 2, "down")
    # The old earlier/later names, and anything else, are refused.
    for unknown in ("earlier", "later", "", "sideways"):
        with pytest.raises(ValueError, match="up or down"):
            move(entries, 1, unknown)
    with pytest.raises(ValueError, match="The rule cannot move further."):
        move(entries, 0, "up", "The rule cannot move further.")
    assert entries == ["c", "a", "b"]

    controls = [
        ("bypass", "Bypass", "b"),
        ("up", "Up", "u"),
        ("down", "Down", "d"),
    ]
    first = entry_actions(0, 2, "0", controls)
    assert [a["id"] for a in first] == ["bypass", "down"]
    assert first[1] == {
        "id": "down",
        "label": "Down",
        "tooltip": "d",
        "page": "0",
        "action": "down",
    }
    assert [a["id"] for a in entry_actions(0, 1, "0", controls)] == ["bypass"]

    assert number_actions("z") == {
        "edit": "z:set",
        "left": "z:previous",
        "right": "z:next",
        "pageUp": "z:pageUp",
        "pageDown": "z:pageDown",
    }
