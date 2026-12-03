"""Project normal keyboard bindings from the shortcuts displayed by the grid."""

from __future__ import annotations

from copy import deepcopy
import json
from pathlib import Path

_HELP_TEMPLATE = json.loads(
    (Path(__file__).parents[2] / "client/public/help.json").read_text(encoding="utf-8")
)


_WALKING = {
    "ArrowUp": "walkNorth",
    "KeyW": "walkNorth",
    "ArrowDown": "walkSouth",
    "KeyS": "walkSouth",
    "ArrowLeft": "walkWest",
    "KeyA": "walkWest",
    "ArrowRight": "walkEast",
    "KeyD": "walkEast",
}
_PUNCTUATION = {
    "/": "Slash",
    "'": "Quote",
    "=": "Equal",
    "-": "Minus",
    ",": "Comma",
    ".": "Period",
    ";": "Semicolon",
    "[": "BracketLeft",
    "]": "BracketRight",
    "\\": "Backslash",
    "`": "Backquote",
}


def _chord(shortcut: str) -> str:
    if shortcut == "?":
        return "Shift+Slash"
    shift = shortcut.startswith("Shift+")
    key = shortcut.removeprefix("Shift+")
    if len(key) == 1 and "A" <= key <= "Z":
        key = "Key" + key
    elif len(key) == 1 and key.isdigit():
        key = "Digit" + key
    else:
        key = _PUNCTUATION.get(key, key)
    return ("Shift+" if shift else "") + key


def main_key_bindings(commands: list[dict]) -> dict[str, str]:
    """Return a lookup used by both clients, including equivalent held walking keys."""
    bindings = dict(_WALKING)
    for row in commands:
        for shortcut in (row["shortcut"], *row.get("aliases", [])):
            if shortcut:
                chord = _chord(shortcut)
                if chord in {"Shift+KeyK", "ContextMenu", "Shift+F10"}:
                    raise ValueError(f"Reserved context-menu shortcut: {chord}")
                if chord in bindings:
                    raise ValueError(f"Duplicate grid shortcut: {chord}")
                bindings[chord] = row["id"]
    return bindings


def _key_label(chord: str) -> str:
    shift = chord.startswith("Shift+")
    key = chord.removeprefix("Shift+")
    if key.startswith("Key") or key.startswith("Digit"):
        key = key.removeprefix("Key").removeprefix("Digit")
    key = {
        "ArrowUp": "Up arrow",
        "ArrowDown": "Down arrow",
        "ArrowLeft": "Left arrow",
        "ArrowRight": "Right arrow",
        "NumpadAdd": "Numpad plus",
        "NumpadSubtract": "Numpad minus",
    }.get(key, key)
    return ("Shift+" if shift else "") + key


def main_help(commands: list[dict]) -> dict:
    """Resolve the shared help template against the active grid's actual keymap."""
    bindings = main_key_bindings(commands)
    result = deepcopy(_HELP_TEMPLATE)
    help_keys = [
        _key_label(chord)
        for chord, identifier in bindings.items()
        if identifier == "openHelp"
    ]
    result["navigationHint"] = (
        f"Press {' or '.join(help_keys)} for help."
        if help_keys
        else "Use Help to read commands."
    )
    described = set()
    for section in result["sections"]:
        for item in section["items"]:
            identifiers = item.pop("commands", [])
            if not identifiers:
                continue
            described.update(identifiers)
            labels = [
                _key_label(chord)
                for identifier in identifiers
                for chord, command in bindings.items()
                if command == identifier
            ]
            item["keys"] = " / ".join(labels) or "Command menu"
    extra = []
    for command in commands:
        if command["id"] in described:
            continue
        labels = [
            _key_label(chord)
            for chord, identifier in bindings.items()
            if identifier == command["id"]
        ]
        if labels:
            extra.append(
                {
                    "keys": " / ".join(labels),
                    "description": command.get("tooltip") or command["label"],
                }
            )
    if extra:
        result["sections"].append({"title": "Other grid commands", "items": extra})
    return result
