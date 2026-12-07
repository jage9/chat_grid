"""Drain named asynchronous cleanup without skipping failures or abandoning cancellation."""

from __future__ import annotations

import asyncio
from collections.abc import Awaitable, Callable
from inspect import isawaitable
import logging

LOGGER = logging.getLogger(__name__)


def drain_cleanup(
    callbacks: tuple[tuple[str, Callable[[], Awaitable[None]]], ...],
    *,
    ordered: bool = False,
) -> Awaitable[None]:
    """Invoke cancellation portions before yielding, then await every cleanup result.

    Independent packages drain concurrently. Ordered observers drain in their
    declared sequence. Cancellation propagates after all acquired work retires.
    """
    pending: list[tuple[str, Awaitable[None]]] = []
    interrupted = False
    # Invoke synchronous cancellation portions before the first yield. A
    # runnable queued task must not move an old world during restore.
    for kind, callback in callbacks:
        try:
            cleanup = callback()
            if not isawaitable(cleanup):
                raise TypeError("Runtime shutdown must return an awaitable.")
            pending.append((kind, cleanup))
        except asyncio.CancelledError:
            interrupted = True
        except BaseException as error:
            LOGGER.error("runtime cleanup failed kind=%s", kind, exc_info=error)

    async def finish(kind: str, cleanup: Awaitable[None]) -> None:
        nonlocal interrupted
        try:
            await cleanup
        except asyncio.CancelledError:
            interrupted = True
        except BaseException as error:
            LOGGER.error("runtime cleanup failed kind=%s", kind, exc_info=error)

    async def sequence() -> None:
        for owner, cleanup in pending:
            await finish(owner, cleanup)

    async def drain() -> None:
        nonlocal interrupted
        completed = (
            asyncio.create_task(sequence())
            if ordered
            else asyncio.gather(*(finish(owner, cleanup) for owner, cleanup in pending))
        )
        while not completed.done():
            try:
                await asyncio.shield(completed)
            except asyncio.CancelledError:
                interrupted = True
        completed.result()
        if interrupted:
            raise asyncio.CancelledError

    return drain()
