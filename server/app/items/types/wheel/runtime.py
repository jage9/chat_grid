"""Own delayed wheel announcements through item and session lifecycle changes."""

from __future__ import annotations

import asyncio
from collections.abc import Awaitable, Callable
from typing import TYPE_CHECKING
from ....client import ClientConnection
from ....item_types import ItemUseResult
from ....protocol_models.chat import BroadcastChatMessagePacket
from ....protocol_models.items import WorldItem
from ....runtime_tasks import cancel_and_join
from ....runtime_tasks import RuntimeTasks

if TYPE_CHECKING:
    from ...runtime_services import RuntimeServices


class WheelRuntime:
    """Cancel pending announcements when their item, actor or world disappears."""

    def __init__(
        self,
        host: RuntimeServices,
        sleep: Callable[[float], Awaitable[None]] | None = None,
    ) -> None:
        self._work = RuntimeTasks()
        self.host = host
        self.sleep = sleep or self._work.sleep
        self.tasks: dict[asyncio.Task[None], tuple[str, str]] = {}

    def schedule_result(
        self, client: ClientConnection, item: WorldItem, result: ItemUseResult
    ) -> None:
        """Retain each independently overlapping spin until its announcement completes."""
        if result.delayed_self_message is None or result.delayed_others_message is None:
            return

        self_message = result.delayed_self_message
        others_message = result.delayed_others_message

        async def publish() -> None:
            await self.sleep(3)
            if (
                self.host.items.get(item.id) is not item
                or client.websocket not in self.host.clients
            ):
                return
            await self.host.delivery.broadcast(
                BroadcastChatMessagePacket(
                    type="chat_message",
                    message=others_message,
                    system=True,
                ),
                exclude=client,
            )
            await self.host.delivery.send(
                client,
                BroadcastChatMessagePacket(
                    type="chat_message",
                    message=self_message,
                    system=True,
                ),
            )

        task = self._work.spawn((item.id, client.id), publish())
        self.tasks[task] = (item.id, client.id)

        def completed(finished: asyncio.Task[None]) -> None:
            self.tasks.pop(finished, None)

        task.add_done_callback(completed)

    async def item_removed(self, item: WorldItem) -> None:
        """Cancel all delayed spins belonging to a removed wheel."""
        await cancel_and_join(
            task for task, owner in tuple(self.tasks.items()) if owner[0] == item.id
        )

    async def client_disconnected(self, client: ClientConnection) -> None:
        """Cancel announcements owned by a departing actor."""
        await cancel_and_join(
            task for task, owner in tuple(self.tasks.items()) if owner[1] == client.id
        )

    def shutdown(self) -> Awaitable[None]:
        """Cancel before yielding so restore cannot publish old-world outcomes."""
        self.tasks.clear()
        return self._work.close()


def create_runtime(host: RuntimeServices) -> WheelRuntime:
    """Bind wheel behavior to authoritative shared item operations."""
    return WheelRuntime(host)
