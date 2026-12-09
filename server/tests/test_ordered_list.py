"""The ordered-list mechanics effects, elevator stops and rules share, tested once."""

import pytest

from app.ordered_list import can_move, entry_actions, entry_index, move, number_actions


def test_indexes_moves_and_offered_actions():
    assert entry_index("2", 3, "Gone.") == 2
    for bad in ("3", "-1", "x", "١"):
        with pytest.raises(ValueError, match="Gone."):
            entry_index(bad, 3, "Gone.")

    assert can_move(0, 1) == ()
    assert can_move(0, 3) == ("later",) and can_move(2, 3) == ("earlier",)
    entries = ["a", "b", "c"]
    assert move(entries, 2, "earlier") == 1 and entries == ["a", "c", "b"]
    assert move(entries, 0, "down") == 1 and entries == ["c", "a", "b"]
    with pytest.raises(ValueError, match="It cannot move further."):
        move(entries, 2, "later")
    with pytest.raises(ValueError, match="The rule cannot move further."):
        move(entries, 0, "up", "The rule cannot move further.")
    assert entries == ["c", "a", "b"]

    controls = [
        ("bypass", "Bypass", "b"),
        ("earlier", "Up", "u"),
        ("later", "Down", "d"),
    ]
    first = entry_actions(0, 2, "0", controls)
    assert [a["id"] for a in first] == ["bypass", "later"]
    assert first[1] == {
        "id": "later",
        "label": "Down",
        "tooltip": "d",
        "page": "0",
        "action": "later",
    }
    assert [a["id"] for a in entry_actions(0, 1, "0", controls)] == ["bypass"]

    assert number_actions("z") == {
        "edit": "z:set",
        "left": "z:previous",
        "right": "z:next",
        "pageUp": "z:pageUp",
        "pageDown": "z:pageDown",
    }
