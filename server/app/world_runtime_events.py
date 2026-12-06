"""Translate committed public changes into internal runtime notifications once."""

from __future__ import annotations

from typing import TYPE_CHECKING

from .models import (
    BroadcastPositionPacket,
    ItemRemovePacket,
    ItemUpsertPacket,
    RegionRemovePacket,
    RegionUpsertPacket,
    WorldRestoredPacket,
)
from .world_events import WorldEvent
from .world_readouts import regions_at

if TYPE_CHECKING:
    from .server import SignalingServer


class WorldRuntimeEvents:
    """Bridge committed broadcasts and maintain authoritative region membership."""

    def __init__(self, server: SignalingServer) -> None:
        self.server = server
        self._positions: dict[str, tuple] = {}
        server.world_events.subscribe(
            "world:regions", ["movement", "connected"], self._membership
        )

    def forget(self, entity_id: str) -> None:
        """Drop a departed session's position baseline."""
        self._positions.pop(entity_id, None)

    async def _membership(self, event: WorldEvent) -> None:
        client = next(
            (c for c in self.server.clients.values() if c.id == event.entity_id), None
        )
        if client is None:
            return
        members = regions_at(self.server, client.x, client.y, client.z)
        transitions = self.server.world_membership.update(
            client.id, (r.id for r in members)
        )
        for transition in transitions:
            await self.server.world_events.publish(transition)
        if transitions:
            await self.server.world_events.publish(
                WorldEvent("region_membership", client.id)
            )

    async def observe(self, packet: object) -> None:
        """Notify after commit and before transport fanout, including empty rosters."""
        events = self.server.world_events
        if isinstance(packet, BroadcastPositionPacket):
            position = (packet.x, packet.y, packet.z, packet.acousticZoneId)
            if self._positions.get(packet.id) != position:
                self._positions[packet.id] = position
                await events.publish(WorldEvent("movement", packet.id))
        elif isinstance(packet, ItemUpsertPacket):
            await events.publish(WorldEvent("item_updated", packet.item.id))
        elif isinstance(packet, ItemRemovePacket):
            events.release("item:" + packet.itemId)
            await events.publish(WorldEvent("item_removed", packet.itemId))
        elif isinstance(packet, (RegionUpsertPacket, RegionRemovePacket)):
            for client in tuple(self.server.clients.values()):
                await self._membership(WorldEvent("region_membership", client.id))
        elif isinstance(packet, WorldRestoredPacket):
            events.release_scope("item:")
            self._positions.clear()
            self.server.world_membership.clear()
