"""Ordered server teardown while world storage and authorization remain available."""

from __future__ import annotations

import asyncio
from collections.abc import Awaitable, Callable
from typing import TYPE_CHECKING

from .runtime_cleanup import drain_cleanup
from .runtime_tasks import cancel_and_join

if TYPE_CHECKING:
    from .server import SignalingServer


def _synchronous(callback: Callable[[], None]) -> Callable[[], Awaitable[None]]:
    async def completed() -> None:
        pass

    def invoke() -> Awaitable[None]:
        callback()
        return completed()

    return invoke


async def stop_server(server: SignalingServer) -> None:
    """Drain dependent services in order, flush before disposal, and close storage last.

    The websocket serving context already drains live connections before entry.
    Each failing step is isolated; cancellation waits until the remaining steps
    finish. Idle registrations such as durable item placement survive the flush.
    """

    def retire_sessions() -> Awaitable[None]:
        return cancel_and_join(tuple(server._session_retirement_tasks))

    def retire_reboot() -> Awaitable[None]:
        task, server._pending_reboot_task = server._pending_reboot_task, None
        return cancel_and_join((task,) if task is not None else ())

    steps = (
        ("server:events", _synchronous(server.world_events.clear)),
        ("server:proximity", _synchronous(server.proximity.reset)),
        ("server:world-tasks", server._world_tasks.close),
        ("server:retired-sessions", retire_sessions),
        ("server:reboot", retire_reboot),
        ("server:travelators", server.travelator_runtime.stop),
        ("server:doors", server.door_runtime.stop),
        ("server:items", server.item_runtime.shutdown),
        ("server:media", server.media_authorization.stop),
        ("server:state-flush", _synchronous(server._flush_state_save)),
        ("server:item-disposal", server.item_runtime.dispose),
        ("server:final-proximity", _synchronous(server.proximity.reset)),
        ("server:authorization-storage", _synchronous(server.auth_service.close)),
    )
    interrupted = False
    for step in steps:
        try:
            await drain_cleanup((step,))
        except asyncio.CancelledError:
            interrupted = True
    if interrupted:
        raise asyncio.CancelledError
