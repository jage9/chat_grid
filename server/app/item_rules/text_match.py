"""Text comparisons shared by rule triggers and conditions, such as Heard and Variable."""

from __future__ import annotations

TEXT_COMPARISONS = ("equals", "contains", "starts_with", "ends_with")


def text_matches(
    text: str, pattern: str, comparison: str, case_sensitive: bool
) -> bool:
    """Whether `text` matches `pattern` by one of TEXT_COMPARISONS."""
    if not case_sensitive:
        text, pattern = text.casefold(), pattern.casefold()
    if comparison == "equals":
        return text == pattern
    if comparison == "contains":
        return pattern in text
    if comparison == "starts_with":
        return text.startswith(pattern)
    if comparison == "ends_with":
        return text.endswith(pattern)
    raise ValueError(f"Unknown text comparison: {comparison}")


def case_field(visible_for: str) -> dict:
    """A Case sensitive switch shown only while a text comparison is chosen."""
    return {
        "id": "case_sensitive",
        "label": "Case sensitive",
        "tooltip": "When on, capital and small letters must match too.",
        "valueType": "boolean",
        "default": False,
        "visibleWhen": {visible_for: list(TEXT_COMPARISONS)},
    }
