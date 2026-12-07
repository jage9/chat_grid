"""Durable service contracts shared by the world store and item packages."""

from collections.abc import Callable
from dataclasses import dataclass
from pathlib import Path
from typing import Generic, Protocol, TypeVar, runtime_checkable


@runtime_checkable
class DurableService(Protocol):
    """Common codec for ordinary persistence, checkpoint staging and publication."""

    state_file: Path | None

    def dump_state(self) -> object: ...
    def restore_state(self, raw: object) -> None: ...


Store = TypeVar("Store", bound=DurableService)
DatasetWarnings = Callable[[dict[str, object]], list[str]]


@dataclass(frozen=True)
class ItemDataset(Generic[Store]):
    """Declare a package-owned world dataset and its live or staged constructor."""

    name: str
    create: Callable[[Path | None], Store]
    warnings: DatasetWarnings | None = None
    label: str | None = None

    @property
    def filename(self) -> str:
        """Use the same filename in the live world and every checkpoint."""
        return self.name + ".json"
