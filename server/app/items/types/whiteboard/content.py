"""Whiteboard-specific policies for shared bounded text validation."""

from ...text_capability import TextPolicy
from .definition import MAX_MESSAGE_LENGTH

SUBMITTED_TEXT = TextPolicy(
    maximum=MAX_MESSAGE_LENGTH,
    type_error="A message cannot be empty.",
    empty_error="A message cannot be empty.",
    length_error=f"Messages can have up to {MAX_MESSAGE_LENGTH} characters.",
    strip=True,
)
STORED_TEXT = TextPolicy(
    maximum=MAX_MESSAGE_LENGTH,
    type_error="Invalid whiteboard message text.",
    empty_error="Invalid whiteboard message text.",
    length_error="Invalid whiteboard message text.",
)
