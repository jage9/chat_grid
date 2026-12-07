"""Validate projected dictionaries without changing their mapping access contract."""

from collections.abc import Callable
from typing import Any
from pydantic import BaseModel


def entity_rows(model: Callable[[], type[BaseModel]], rows: Any) -> Any:
    """Normalize public entity rows through their authoritative entity model."""
    if not isinstance(rows, list):
        return rows  # The annotated list contract reports the input shape error.
    return [
        model().model_validate(row).model_dump(mode="json", exclude_none=True)
        for row in rows
    ]
