"""Clock-driven owned tasks and explicit serial scheduling policies for world runtimes."""

from __future__ import annotations

import asyncio
import logging
import math
import time
from collections.abc import Awaitable, Callable, Coroutine, Hashable, Iterable
from typing import Any, Literal, Protocol

LOGGER = logging.getLogger(__name__)


class RuntimeClock(Protocol):
    """Monotonic deadlines and cooperative waits, injectable without wall-clock sleeps."""

    def now(self) -> float: ...
    async def sleep(self, seconds: float) -> None: ...


class SystemRuntimeClock:
    """Read monotonic time; resolve asyncio.sleep dynamically for existing test adapters."""

    def now(self) -> float:
        return time.monotonic()

    async def sleep(self, seconds: float) -> None:
        await asyncio.sleep(seconds)


class RuntimeTasks:
    """Own asynchronous work by stable item/session/runtime identity."""

    def __init__(self, *, clock: RuntimeClock | None = None) -> None:
        self.clock = clock or SystemRuntimeClock()
        self._tasks: dict[Hashable, set[asyncio.Task[None]]] = {}

    async def sleep(self, seconds: float) -> None:
        """Wait through the runtime clock, preserving ordinary cancellation semantics."""
        await self.clock.sleep(seconds)

    def spawn(
        self, owner: Hashable, work: Coroutine[Any, Any, None]
    ) -> asyncio.Task[None]:
        """Register before execution and report failures without changing await semantics."""
        try:
            task = asyncio.create_task(work)
        except BaseException:
            work.close()
            raise
        owned = self._tasks.setdefault(owner, set())
        owned.add(task)

        def completed(done: asyncio.Task[None]) -> None:
            owned.discard(done)
            if not owned and self._tasks.get(owner) is owned:
                del self._tasks[owner]
            if not done.cancelled() and (error := done.exception()) is not None:
                LOGGER.error("Owned runtime task failed for %r", owner, exc_info=error)

        task.add_done_callback(completed)
        return task

    def periodic(
        self,
        owner: Hashable,
        interval: float,
        callback: Callable[[], Awaitable[None]],
        *,
        first: Literal["immediate", "after_delay"],
        cadence: Literal["fixed_delay", "fixed_rate"],
        on_error: Callable[[Exception], None] | None,
    ) -> asyncio.Task[None]:
        """Run serial callbacks; fixed-rate skips missed deadlines instead of bursting."""
        if not math.isfinite(interval) or interval <= 0:
            raise ValueError("interval must be positive and finite")
        if first not in {"immediate", "after_delay"} or cadence not in {
            "fixed_delay",
            "fixed_rate",
        }:
            raise ValueError("unknown scheduling policy")

        async def run() -> None:
            deadline = self.clock.now() + (interval if first == "after_delay" else 0)
            if first == "after_delay":
                await self.sleep(interval)
            while True:
                try:
                    await callback()
                except Exception as error:
                    if on_error is None:
                        raise
                    on_error(error)
                # A callback can retire its own owner or close the runtime. Let
                # that callback finish, without joining itself or starting a
                # further tick. A replacement has its own task identity.
                if asyncio.current_task() not in self._tasks.get(owner, ()):
                    return
                if cadence == "fixed_delay":
                    await self.sleep(interval)
                else:
                    deadline += interval
                    now = self.clock.now()
                    if deadline < now:
                        deadline += math.ceil((now - deadline) / interval) * interval
                    await self.sleep(max(0, deadline - now))

        return self.spawn(owner, run())

    def cancel(self, owner: Hashable) -> Awaitable[None]:
        """Retire an owner before yielding; an invoking callback may finish its current tick."""
        return cancel_and_join(self._tasks.pop(owner, ()))

    def close(self) -> Awaitable[None]:
        """Retire work before yielding; allow a calling tick to finish and later restart.

        Closing is reusable for world restoration. A current owned caller is
        detached, not canceled or joined; periodic work stops after that callback.
        One-shot callers retain responsibility for returning after lifecycle work.
        """
        tasks = tuple(task for owned in self._tasks.values() for task in owned)
        self._tasks.clear()
        return cancel_and_join(tasks)


def cancel_and_join(tasks: Iterable[asyncio.Task[None]]) -> Awaitable[None]:
    """Cancel siblings before yielding and join cleanup, never cancel or await self.

    An owned callback may initiate teardown. It completes cooperatively after
    sibling cleanup; awaiting or canceling that same task here would deadlock or
    interrupt the lifecycle operation that it is responsible for completing.
    """
    try:
        current = asyncio.current_task()
    except RuntimeError:
        current = None
    pending = tuple(task for task in tasks if task is not current)
    for task in pending:
        task.cancel()

    async def join() -> None:
        await asyncio.gather(*pending, return_exceptions=True)

    return join()
