"""Coordinate cancellation of tasks owned by the live world."""

from __future__ import annotations

import asyncio
from collections.abc import Awaitable, Callable, Coroutine, Hashable, Iterable
from typing import Any


class RuntimeTasks:
    """Own cancellable work by stable runtime, item or connection identity."""

    def __init__(
        self, *, sleep: Callable[[float], Awaitable[None]] = asyncio.sleep
    ) -> None:
        """Use an injectable delay for deterministic timing tests."""
        self._sleep = sleep
        self._tasks: dict[Hashable, set[asyncio.Task[None]]] = {}

    def spawn(
        self, owner: Hashable, work: Coroutine[Any, Any, None]
    ) -> asyncio.Task[None]:
        """Register work before it can run and release ownership on completion."""
        task = asyncio.create_task(work)
        self._tasks.setdefault(owner, set()).add(task)

        def completed(done: asyncio.Task[None]) -> None:
            owned = self._tasks.get(owner)
            if owned is not None:
                owned.discard(done)
                if not owned:
                    del self._tasks[owner]

        task.add_done_callback(completed)
        return task

    def periodic(
        self,
        owner: Hashable,
        interval: float,
        callback: Callable[[], Awaitable[None]],
        *,
        on_error: Callable[[Exception], None],
    ) -> asyncio.Task[None]:
        """Run serial ticks after each delay, without overlapping or catch-up bursts."""
        if interval <= 0:
            raise ValueError("interval must be positive")

        async def run() -> None:
            while True:
                await self._sleep(interval)
                try:
                    await callback()
                except Exception as error:
                    on_error(error)

        return self.spawn(owner, run())

    def cancel(self, owner: Hashable) -> Awaitable[None]:
        """Cancel all current work for an owner synchronously, then join cleanup."""
        return cancel_and_join(self._tasks.pop(owner, ()))

    def close(self) -> Awaitable[None]:
        """Cancel every owner before yielding; the scheduler can then be reused."""
        tasks = tuple(task for owned in self._tasks.values() for task in owned)
        self._tasks.clear()
        return cancel_and_join(tasks)


def cancel_and_join(tasks: Iterable[asyncio.Task[None]]) -> Awaitable[None]:
    """Cancel every task before yielding control, then wait for cleanup."""
    pending = tuple(tasks)
    for task in pending:
        task.cancel()

    async def join() -> None:
        await asyncio.gather(*pending, return_exceptions=True)

    return join()
