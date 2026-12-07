"""Serialized startup, rollback and teardown for registered runtime packages."""

from __future__ import annotations

import asyncio
from collections.abc import Awaitable, Callable
from inspect import isawaitable
import logging

from .runtime_contract import RuntimeHooks
from ..runtime_cleanup import drain_cleanup

LOGGER = logging.getLogger(__name__)


class RuntimeLifecycle:
    """Await partial-start rollback and distinguish reusable stop from final disposal."""

    def __init__(
        self,
        *,
        packages: Callable[[], tuple[tuple[str, RuntimeHooks], ...]],
        before_start: Callable[[], None],
        stop_shared: Callable[[], Awaitable[None]],
        dispose: Callable[[], None],
    ) -> None:
        self._packages = packages
        self._before_start = before_start
        self._stop_shared = stop_shared
        self._dispose = dispose
        self._lock = asyncio.Lock()
        self.running = False
        self._disposed = False

    async def start(self) -> None:
        """Start serially, including a failing package in awaited rollback."""
        async with self._lock:
            if self._disposed:
                raise RuntimeError("Runtime packages have been disposed.")
            if self.running:
                return
            started: list[tuple[str, RuntimeHooks]] = []
            try:
                self._before_start()
                for kind, hooks in self._packages():
                    started.append((kind, hooks))
                    if hooks.start is not None:
                        result = hooks.start()
                        if result is not None:
                            if not isawaitable(result):
                                raise TypeError(
                                    "Runtime start must return None or an awaitable."
                                )
                            await result
            except BaseException:
                self.running = False
                try:
                    await self._cleanup(tuple(reversed(started)))
                except BaseException:
                    LOGGER.exception("runtime startup rollback interrupted")
                raise
            self.running = True

    async def shutdown(self) -> None:
        """Drain all active work; retain idle registrations so restoration can restart."""
        async with self._lock:
            if self._disposed:
                return
            self.running = False
            await self._cleanup(tuple(reversed(self._packages())))

    async def dispose(self) -> None:
        """Permanently drain work and release synchronous constructor resources once."""
        async with self._lock:
            if self._disposed:
                return
            self.running = False
            try:
                await self._cleanup(tuple(reversed(self._packages())))
            finally:
                self._disposed = True
                self._dispose()

    async def _cleanup(self, packages: tuple[tuple[str, RuntimeHooks], ...]) -> None:
        callbacks = tuple((kind, hooks.shutdown) for kind, hooks in packages) + (
            ("shared", self._stop_shared),
        )
        await drain_cleanup(callbacks)
