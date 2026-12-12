"""Committed world notifications and indexed membership, before transport fanout."""

from __future__ import annotations

from typing import TYPE_CHECKING
from dataclasses import dataclass
from math import floor

from .acoustic_zones import acoustic_point
from .acoustics import AcousticPoint
from .client import ClientConnection
from .protocol_models.player import BroadcastPositionPacket
from .protocol_models.items import ItemRemovePacket, ItemUpsertPacket
from .protocol_models.builder import (
    RegionRemovePacket,
    RegionUpsertPacket,
    StructureRemovePacket,
    StructureUpsertPacket,
)
from .protocol_models.spaces import WallDoor, WallStructure
from .world_events import Membership, WorldEvent

if TYPE_CHECKING:
    from .server import SignalingServer


@dataclass(frozen=True)
class _DoorState:
    """Snapshot door properties and placement without public presentation metadata."""

    location: tuple[int, int, int, str]
    door: WallDoor


class WorldRuntimeEvents:
    """Observe canonical commits once, independently of recipients or wire projections.

    Movement broadcasts cover walking, teleportation, cabins and carried sources.
    Explicit lifecycle methods handle admission, disconnect and restore ordering.
    Observers may schedule work, but must not mutate world state inline.
    """

    def __init__(self, server: SignalingServer) -> None:
        self.server = server
        self._clients: dict[str, ClientConnection] = {}
        self._positions: dict[str, AcousticPoint] = {}
        # Where each enclosed rider last stood outside, for steps when they leave.
        self._boarded: dict[str, AcousticPoint] = {}
        self._restoring = False
        self.membership = Membership()
        self._doors = {
            wall.id: self._door_snapshot(wall)
            for wall in server.structure_service.structures.values()
            if wall.doors
        }

    @staticmethod
    def _door_snapshot(wall: WallStructure) -> dict[str, _DoorState]:
        return {
            door.id: _DoorState(
                (
                    wall.floorZ,
                    wall.startX
                    + (door.offset if wall.orientation == "horizontal" else 0),
                    wall.startY
                    + (door.offset if wall.orientation == "vertical" else 0),
                    wall.orientation,
                ),
                door.model_copy(update={"listEntry": None}, deep=True),
            )
            for door in wall.doors
        }

    async def connected(self, client: ClientConnection) -> None:
        """Announce admitted presence and establish its current membership once."""
        if (
            not client.authenticated
            or not client.world_ready
            or client.revoked
            or client.session_replaced
        ):
            return
        if self._clients.get(client.id) is client:
            return
        self._clients[client.id] = client
        await self.server.world_events.publish(WorldEvent("connected", client.id))
        await self.moved(client)

    async def moved(
        self,
        client: ClientConnection,
        *,
        baseline: bool = False,
        movement: str | None = None,
    ) -> None:
        """Refresh geometry at a canonical position; suppress unchanged updates.

        `movement` names a walk or travelator step; other moves have no direction.
        Region membership and hearing follow the rider in an enclosure. Physical
        step triggers wait until they leave and use the square they boarded from.
        """
        point = acoustic_point(client, self.server.incline_service)
        previous = self._positions.get(client.id)
        if previous == point:
            return
        self._clients[client.id] = client
        self._positions[client.id] = point
        enclosed = client.acoustic_enclosure_zone_id is not None
        if enclosed:
            if previous is not None:
                self._boarded.setdefault(client.id, previous)
        else:
            previous = self._boarded.pop(client.id, previous)
        if not baseline:
            await self.server.world_events.publish(WorldEvent("movement", client.id))
            if not enclosed and previous is not None:
                origin = floor(previous.x), floor(previous.y), floor(previous.z)
                target = client.x, client.y, client.z
                if origin != target:
                    self.server.item_runtime.rules.stepped(
                        client, origin, target, directional=movement is not None
                    )
        await self._membership(client, point, notify=not baseline)
        await self.server.proximity.move(client.id, point, notify=not baseline)

    async def _membership(
        self, client: ClientConnection, point: AcousticPoint, *, notify: bool = True
    ) -> None:
        enclosed = client.acoustic_enclosure_zone_id is not None
        boarding = self._boarded.get(client.id) if enclosed else None
        planar_position = (
            (floor(boarding.x), floor(boarding.y), floor(boarding.z))
            if boarding is not None
            else (client.x, client.y, client.z)
        )
        transitions = self.membership.update(
            client.id,
            (
                region.id
                for region in self.server.region_service.at_position(
                    point.x,
                    point.y,
                    point.z,
                    planar_position=planar_position,
                )
                if not enclosed or boarding is not None or region.startZ != region.endZ
            ),
        )
        if notify and transitions:
            for event in transitions:
                await self.server.world_events.publish(event)
            await self.server.world_events.publish(
                WorldEvent("region_membership", client.id)
            )

    async def disconnected(self, client: ClientConnection) -> None:
        """Release session observers before final exits and disconnection notification."""
        self.server.pa_system.forget(client.id)
        events = self.server.world_events
        events.release("session:" + client.id)
        self.server.proximity.release("session:" + client.id)
        self.server.proximity.release_source(client.id)
        self._clients.pop(client.id, None)
        self._positions.pop(client.id, None)
        self._boarded.pop(client.id, None)
        for event in self.membership.remove(client.id):
            await events.publish(event)
        await self.server.proximity.remove_actor(client.id)
        await events.publish(WorldEvent("disconnected", client.id))

    def begin_restore(self) -> None:
        """Clear old memberships once, before corrected positions seed the new world."""
        self._restoring = True
        self.server.item_runtime.rules.items_changed()
        self.server.world_events.release_scope("item:")
        self.server.world_events.release_scope("session:")
        self.server.proximity.reset()
        self._positions.clear()
        self._boarded.clear()
        self.membership.clear()

    async def seed_restore(self) -> None:
        """Seed retained actors silently and always reenable committed observations."""
        self._clients = {client.id: client for client in self.server.clients.values()}
        self._doors = {
            wall.id: self._door_snapshot(wall)
            for wall in self.server.structure_service.structures.values()
            if wall.doors
        }
        try:
            for client in self._clients.values():
                await self.moved(client, baseline=True)
        finally:
            self._restoring = False

    async def abort_restore(self) -> None:
        """Recover baselines after failed reconciliation without a success notification."""
        self._positions.clear()
        self._boarded.clear()
        self.membership.clear()
        self.server.proximity.reset()
        try:
            await self.seed_restore()
        finally:
            self._restoring = False

    async def restored(self) -> None:
        """Announce success only after reconciliation and service restart complete."""
        self.server.item_runtime.bind_event_subscriptions()
        await self.server.world_events.publish(
            WorldEvent("world_restored", self.server.instance_id)
        )

    async def observe(self, packet: object) -> None:
        """Receive a committed broadcast once before recipient-specific projections."""
        if self._restoring:
            return
        await self._observe(packet)
        # Tell people a microphone started or stopped picking them up, and
        # resend speakers whose transmitter changed what it plays.
        await self.server.pa_system.announce()
        await self.server.pa_system.publish_feeds()

    async def _observe(self, packet: object) -> None:
        events = self.server.world_events
        if isinstance(packet, BroadcastPositionPacket):
            client = self._clients.get(packet.id)
            if client is None:
                client = self.server.item_runtime.get_client_by_id(packet.id)
            if client is not None:
                await self.moved(client, movement=packet.movement)
        elif isinstance(packet, ItemUpsertPacket):
            self.server.item_runtime.rules.items_changed(packet.item.id)
            await self.server.proximity.refresh_source(packet.item.id)
            await self.server.item_runtime.rules.prompts.recheck(packet.item.id)
            await events.publish(WorldEvent("item_updated", packet.item.id))
        elif isinstance(packet, ItemRemovePacket):
            self.server.item_runtime.rules.items_changed(packet.itemId)
            events.release("item:" + packet.itemId)
            self.server.proximity.release("item:" + packet.itemId)
            self.server.proximity.release_source(packet.itemId)
            await events.publish(WorldEvent("item_removed", packet.itemId))
        elif isinstance(packet, (RegionUpsertPacket, RegionRemovePacket)):
            for client in tuple(self._clients.values()):
                await self._membership(
                    client, acoustic_point(client, self.server.incline_service)
                )
        elif isinstance(packet, (StructureUpsertPacket, StructureRemovePacket)):
            wall_id = (
                packet.structure.id
                if isinstance(packet, StructureUpsertPacket)
                else packet.structureId
            )
            current = (
                self._door_snapshot(packet.structure)
                if isinstance(packet, StructureUpsertPacket)
                else {}
            )
            previous = self._doors.pop(wall_id, {})
            if current:
                self._doors[wall_id] = current
            for door_id in sorted(previous.keys() | current.keys()):
                if previous.get(door_id) != current.get(door_id):
                    await events.publish(WorldEvent("door_changed", door_id, wall_id))
