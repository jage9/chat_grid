"""Run a package's periodic action through the shared runtime scheduler."""

from __future__ import annotations

from collections.abc import Awaitable, Callable
from dataclasses import dataclass
from inspect import iscoroutinefunction, signature
import math
from typing import TYPE_CHECKING

from .capabilities import ItemCapability
from ..runtime_tasks import RuntimeTasks

if TYPE_CHECKING:
    from .runtime_services import RuntimeServices
    from .runtime_contract import RuntimeHooks


@dataclass(frozen=True)
class PeriodicAction:
    """One serial action that runs immediately and waits after each completion."""

    interval: float
    tick: Callable[[], Awaitable[None]]
    on_error: Callable[[Exception], None] | None = None

    def __post_init__(self) -> None:
        if not math.isfinite(self.interval) or self.interval <= 0:
            raise ValueError("Periodic actions require a finite positive interval.")
        if not iscoroutinefunction(self.tick):
            raise TypeError("Periodic actions require an asynchronous tick.")
        signature(self.tick).bind()
        if self.on_error is not None:
            if iscoroutinefunction(self.on_error):
                raise TypeError("Periodic error handlers must be synchronous.")
            signature(self.on_error).bind(Exception())


def _timed_runtime(
    services: RuntimeServices, kind: str, authored: object
) -> RuntimeHooks:
    from .runtime_contract import RuntimeHooks

    action = getattr(authored, "periodic_action", None)
    if not isinstance(action, PeriodicAction):
        raise TypeError("A timed item must supply a PeriodicAction.")
    work = RuntimeTasks()

    def start() -> None:
        work.periodic(
            kind,
            action.interval,
            action.tick,
            first="immediate",
            cadence="fixed_delay",
            on_error=action.on_error,
        )

    return RuntimeHooks(start=start, shutdown=work.close)


def timed_capability() -> ItemCapability:
    """Acquire idle scheduling hooks for the authored runtime's periodic action."""
    return ItemCapability("timed", runtime_factory=_timed_runtime)
