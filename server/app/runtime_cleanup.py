"""Drain named asynchronous cleanup without skipping failures or abandoning cancellation."""

from __future__ import annotations

import asyncio
from collections.abc import Awaitable, Callable
from inspect import isawaitable
import logging

LOGGER = logging.getLogger(__name__)


async def drain_cleanup(
    callbacks: tuple[tuple[str, Callable[[], Awaitable[None]]], ...],
) -> None:
    """Invoke cancellation portions before yielding, then await every cleanup result.

    Independent package cleanup may share a batch. Owners with dependencies call
    this with one step at a time in their required order. Caller cancellation is
    propagated only after the batch has completed; callback failures are logged.
    """
    pending: list[Awaitable[None]] = []
    owners: list[str] = []
    failures: list[tuple[str, BaseException]] = []
    # Invoke synchronous cancellation portions before the first yield. A
    # runnable queued task must not move an old world during restore.
    for kind, callback in callbacks:
        try:
            cleanup = callback()
            if not isawaitable(cleanup):
                raise TypeError("Runtime shutdown must return an awaitable.")
            pending.append(cleanup)
            owners.append(kind)
        except BaseException as error:
            failures.append((kind, error))
    completed = asyncio.gather(*pending, return_exceptions=True)
    interrupted = False
    # Cancellation cannot strand another package's cleanup or release the
    # lifecycle lock while its resources are still being retired.
    while not completed.done():
        try:
            await asyncio.shield(completed)
        except asyncio.CancelledError:
            interrupted = True
    for kind, result in (*failures, *zip(owners, completed.result())):
        if isinstance(result, BaseException):
            LOGGER.error("runtime shutdown failed kind=%s", kind, exc_info=result)
    if interrupted:
        raise asyncio.CancelledError
