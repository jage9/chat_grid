"""Runtime-enabled counter example with a package-owned validated request."""

from __future__ import annotations
import asyncio
from collections.abc import Awaitable, Callable
from typing import Literal
from pydantic import Field, StrictInt
from ....models import BasePacket, WorldItem, ItemInteractionResultPacket
from ....client import ClientConnection
from ....runtime_tasks import RuntimeTasks, cancel_and_join
from ...runtime_services import RuntimeServices
from ...runtime_packets import RuntimePacket


class CounterPulsePacket(BasePacket):
    """Request a delayed current-value readout against the displayed item version."""

    type: Literal["counter_pulse"] = "counter_pulse"
    itemId: str = Field(min_length=1, max_length=128)
    expectedVersion: StrictInt = Field(ge=1)
    requestId: str = Field(min_length=1, max_length=128)


class CounterRuntime:
    """Own independent readouts while ordinary counter use stays in its action module."""

    def __init__(self, services: RuntimeServices) -> None:
        self._work = RuntimeTasks()
        self.services = services
        self.sleep: Callable[[float], Awaitable[None]] = self._work.sleep
        self.tasks: dict[asyncio.Task[None], tuple[str, str]] = {}

    def custom_packets(self, services: RuntimeServices) -> tuple[RuntimePacket, ...]:
        """Supply schema, authorization, budget and handler through registration."""
        return (
            RuntimePacket(CounterPulsePacket, self.pulse, "item.use", "item_updates"),
        )

    async def pulse(self, actor: ClientConnection, packet: BasePacket) -> None:
        """Recheck version and current action offer before scheduling a readout."""
        assert isinstance(packet, CounterPulsePacket)
        item = self.services.items.get(packet.itemId)
        valid = (
            item is not None
            and item.type == "counter"
            and item.version == packet.expectedVersion
        )
        valid = valid and any(
            action.id == "use"
            for action in self.services.available_actions(actor, item)
        )
        if not valid:
            await self.services.delivery.send(
                actor,
                ItemInteractionResultPacket(
                    type="item_interaction_result",
                    itemId=packet.itemId,
                    requestId=packet.requestId,
                    ok=False,
                    message="Review the current counter.",
                ),
            )
            return
        assert item is not None

        async def readout() -> None:
            await self.sleep(0.05)
            if (
                self.services.items.get(item.id) is item
                and actor.authenticated
                and actor.world_ready
                and not actor.revoked
                and self.services.client_has_permission(actor, "item.use")
            ):
                await self.services.delivery.send(
                    actor,
                    ItemInteractionResultPacket(
                        type="item_interaction_result",
                        itemId=item.id,
                        requestId=packet.requestId,
                        ok=True,
                        message=f"Counter value {item.params['value']}.",
                    ),
                )

        task = self._work.spawn((item.id, actor.id), readout())
        self.tasks[task] = (item.id, actor.id)

        def completed(done: asyncio.Task[None]) -> None:
            self.tasks.pop(done, None)

        task.add_done_callback(completed)

    async def item_removed(self, item: WorldItem) -> None:
        """Retire readouts owned by a deleted counter."""
        await cancel_and_join(
            task for task, owner in tuple(self.tasks.items()) if owner[0] == item.id
        )

    async def client_disconnected(self, actor: ClientConnection) -> None:
        """Retire the departing actor's readouts."""
        await cancel_and_join(
            task for task, owner in tuple(self.tasks.items()) if owner[1] == actor.id
        )

    def shutdown(self) -> Awaitable[None]:
        """Cancel before yielding on restore or shutdown."""
        self.tasks.clear()
        return self._work.close()


def create_runtime(services: RuntimeServices) -> CounterRuntime:
    """Construct a discovered runtime without central type aliases or dispatch cases."""
    return CounterRuntime(services)
