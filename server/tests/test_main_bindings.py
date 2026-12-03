"""Check the welcome keymap consumed by both physical input adapters."""

import json
from pathlib import Path

from app.command_palette import COMMANDS


def test_welcome_bindings_follow_grid_shortcuts(world, monkeypatch):
    fixture = Path(__file__).parents[2] / "client/src/input/keyBindings.fixture.json"
    ui = world.server._build_ui_definitions
    assert ui()["commandMetadata"]["bindings"] == json.loads(fixture.read_text())
    coordinates = next(row for row in COMMANDS if row["id"] == "speakCoordinates")
    monkeypatch.setitem(coordinates, "shortcut", "Shift+J")
    metadata = ui()["commandMetadata"]
    assert metadata["bindings"]["Shift+KeyJ"] == "speakCoordinates"
    assert "KeyC" not in metadata["bindings"]
    assert coordinates in metadata["mainModeActions"]


def test_active_help_resolves_changed_and_grouped_grid_shortcuts(world, monkeypatch):
    coordinates = next(row for row in COMMANDS if row["id"] == "speakCoordinates")
    turn_left = next(row for row in COMMANDS if row["id"] == "turnLeft")
    open_help = next(row for row in COMMANDS if row["id"] == "openHelp")
    monkeypatch.setitem(coordinates, "shortcut", "Shift+J")
    monkeypatch.setitem(turn_left, "shortcut", "T")
    monkeypatch.setitem(open_help, "shortcut", "Shift+H")
    metadata = world.server._build_ui_definitions()["commandMetadata"]
    assert metadata["help"]["navigationHint"] == "Press Shift+H for help."
    items = [
        item for section in metadata["help"]["sections"] for item in section["items"]
    ]
    assert (
        next(row for row in items if row["description"] == "Speak your coordinates")[
            "keys"
        ]
        == "Shift+J"
    )
    assert (
        next(
            row
            for row in items
            if row["description"] == "Turn facing left/right 45 degrees"
        )["keys"]
        == "T / E"
    )
    assert (
        next(row for row in items if row["description"] == "Previous/next message")[
            "keys"
        ]
        == "Comma / Period"
    )
    assert (
        next(row for row in items if row["description"] == "Move on the grid")["keys"]
        == "Up arrow / W / Down arrow / S / Left arrow / A / Right arrow / D"
    )
    assert {
        "keys": "Alt+S",
        "description": "Move focus to the Settings button. Press Enter to open Settings.",
    } in items
    assert {"keys": "Escape", "description": "Cancel menus and editors"} in items
    assert any(row["keys"] == "Quote" for row in items)
    source = json.loads(
        (Path(__file__).parents[2] / "client/public/help.json").read_text()
    )
    offline = [item for section in source["sections"] for item in section["items"]]
    assert (
        next(row for row in offline if row["description"] == "Speak your coordinates")[
            "keys"
        ]
        == "C"
    )
