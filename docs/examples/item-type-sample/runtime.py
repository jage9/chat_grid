"""Runtime-enabled counter example with a package-owned validated request."""

from __future__ import annotations
import asyncio
from collections.abc import Awaitable, Callable
from typing import Literal
from pydantic import Field, StrictInt
from ....models import BasePacket, WorldItem, ItemInteractionResultPacket
from ....client import ClientConnection
from ....runtime_tasks import RuntimeTasks, cancel_and_join
from ....acoustics import AcousticPoint
from ....world_events import WorldEvent, RuntimeSubscription
from ...runtime_services import RuntimeServices
from ...runtime_packets import RuntimePacket


class CounterPulsePacket(BasePacket):
    """Request a delayed current-value readout against the displayed item version."""

    type: Literal["counter_pulse"] = "counter_pulse"
    itemId: str = Field(min_length=1, max_length=128)
    expectedVersion: StrictInt = Field(ge=1)
    requestId: str = Field(min_length=1, max_length=128)


class CounterArmPacket(BasePacket):
    """Opt into using this counter when the actor next enters its source square."""

    type: Literal["counter_arm"] = "counter_arm"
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
        self.triggers: dict[tuple[str, str], Callable[[], None]] = {}
        self.use_events = 0

    def custom_packets(self, services: RuntimeServices) -> tuple[RuntimePacket, ...]:
        """Supply schema, authorization, budget and handler through registration."""
        return (
            RuntimePacket(CounterPulsePacket, self.pulse, "item.use", "item_updates"),
            RuntimePacket(CounterArmPacket, self.arm, "item.use", "item_updates"),
        )

    def event_subscriptions(
        self, services: RuntimeServices
    ) -> tuple[RuntimeSubscription, ...]:
        """Count accepted uses through the common committed notification."""
        return (RuntimeSubscription(("item_used",), self.used),)

    async def used(self, event: WorldEvent) -> None:
        """Track runtime-only statistics, without mutating authoritative item state."""
        item = self.services.items.get(event.entity_id)
        if item is not None and item.type == "counter":
            self.use_events += 1

    async def arm(self, actor: ClientConnection, packet: BasePacket) -> None:
        """Arm a named, session-owned crossing through the ordinary validated request."""
        assert isinstance(packet, CounterArmPacket)
        item = self.services.items.get(packet.itemId)
        if (
            item is None
            or item.type != "counter"
            or item.version != packet.expectedVersion
            or not any(
                action.id == "use"
                for action in self.services.available_actions(actor, item)
            )
        ):
            await self.services.send_result(
                actor,
                False,
                "secondary_use",
                "Review the current counter.",
                packet.itemId,
                request_id=packet.requestId,
            )
            return
        key = item.id, actor.id
        previous = self.triggers.pop(key, None)
        if previous is not None:
            previous()

        def point() -> AcousticPoint | None:
            current = self.services.items.get(item.id)
            return (
                AcousticPoint(*self.services.get_sound_source(current))
                if current is not None
                else None
            )

        async def crossed(event: WorldEvent) -> None:
            if event.kind == "enter" and event.entity_id == actor.id:
                self._work.spawn(
                    key,
                    self.services.perform_item_use(
                        actor, item.id, packet.expectedVersion
                    ),
                )

        self.triggers[key] = self.services.proximity.watch(
            "session:" + actor.id,
            "counter:" + item.id + ":" + actor.id,
            source_id=item.id,
            point=point,
            radius=0,
            callback=crossed,
            source_actor=lambda: (
                self.services.items[item.id].carrierId
                if item.id in self.services.items
                else None
            ),
        )
        await self.services.send_result(
            actor,
            True,
            "secondary_use",
            "Counter trigger armed. Leave and return to use it.",
            item.id,
            request_id=packet.requestId,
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
        for key in tuple(self.triggers):
            if key[0] == item.id:
                self.triggers.pop(key)()
                await self._work.cancel(key)

    async def client_disconnected(self, actor: ClientConnection) -> None:
        """Retire the departing actor's readouts."""
        await cancel_and_join(
            task for task, owner in tuple(self.tasks.items()) if owner[1] == actor.id
        )
        for key in tuple(self.triggers):
            if key[1] == actor.id:
                self.triggers.pop(key)()
                await self._work.cancel(key)

    def shutdown(self) -> Awaitable[None]:
        """Cancel before yielding on restore or shutdown."""
        self.tasks.clear()
        for release in self.triggers.values():
            release()
        self.triggers.clear()
        return self._work.close()


def create_runtime(services: RuntimeServices) -> CounterRuntime:
    """Construct a discovered runtime without central type aliases or dispatch cases."""
    return CounterRuntime(services)
