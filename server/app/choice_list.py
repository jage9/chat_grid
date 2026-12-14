"""Read and write comma-separated choice lists, where double quotes keep commas.

``Yes, "As I see it, yes", No`` holds three choices. A quote inside a quoted
choice is written twice, as in CSV.
"""

from __future__ import annotations

import csv


def split_choices(text: str) -> list[str]:
    """Return the non-empty choices in a comma-separated list."""
    # CSV permits quoted line breaks, but the editor holds a single line.
    if "\n" in text or "\r" in text:
        raise ValueError("Write choices on one line, separated by commas.")
    try:
        rows = list(csv.reader([text], skipinitialspace=True))
    except csv.Error as exc:
        raise ValueError("Write choices on one line, separated by commas.") from exc
    return [choice.strip() for choice in (rows[0] if rows else []) if choice.strip()]


def join_choices(choices: list[str]) -> str:
    """Write choices back as text, quoting any that contain a comma or quote."""
    return ", ".join(
        '"' + choice.replace('"', '""') + '"'
        if "," in choice or '"' in choice
        else choice
        for choice in choices
    )
