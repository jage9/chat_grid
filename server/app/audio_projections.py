"""Project world-owned voice audiences and accepted movement surfaces."""

from __future__ import annotations

from math import dist
from typing import TYPE_CHECKING

from .acoustic_zones import client_acoustic_zone_id
from .client import ClientConnection
from .delivery import Delivery
from .models import (
    AuthPermissionsPacket,
    BroadcastPositionPacket,
    BroadcastTeleportCompletePacket,
    ItemElevatorStatusPacket,
    ItemRemovePacket,
    ItemUpsertPacket,
    MovementCuePacket,
    UserLeftPacket,
    VoiceSubscriptionsPacket,
    WelcomePacket,
    WorldRestoredPacket,
)

if TYPE_CHECKING:
    from .server import SignalingServer


class AudioProjections:
    """Keep client-independent eligibility and surface selection on the grid."""

    def __init__(self, server: SignalingServer) -> None:
        """Bind current world state and recipient-specific projection baselines."""
        self.server = server
        self._audiences: dict[str, frozenset[str]] = {}
        self._positions: dict[str, dict[str, tuple[int, int, int]]] = {}
        self._source_event: object | None = None
        self._source_peer: ClientConnection | None = None

    def register(self, delivery: Delivery) -> None:
        """Refresh clients after every canonical audience or placement change."""
        delivery.register_projection(
            (
                WelcomePacket,
                BroadcastPositionPacket,
                BroadcastTeleportCompletePacket,
                UserLeftPacket,
                ItemUpsertPacket,
                ItemRemovePacket,
                ItemElevatorStatusPacket,
                AuthPermissionsPacket,
                WorldRestoredPacket,
            ),
            self.voice,
        )
        delivery.register_projection(
            (
                WelcomePacket,
                BroadcastPositionPacket,
                BroadcastTeleportCompletePacket,
                UserLeftPacket,
                WorldRestoredPacket,
            ),
            self.movement,
        )

    def forget(self, client_id: str) -> None:
        """Release baselines even when the last world client disconnects."""
        self._audiences.pop(client_id, None)
        self._positions.pop(client_id, None)
        if self._source_peer is not None and self._source_peer.id == client_id:
            self._source_event = None
            self._source_peer = None
        for positions in self._positions.values():
            positions.pop(client_id, None)

    def _zone_connects(self, client: ClientConnection) -> bool:
        if not client.elevator_id:
            return True
        cabin = self.server.items.get(client.elevator_id)
        # Keep a parked cabin preloaded so its opening fade starts immediately.
        return bool(
            cabin is not None
            and cabin.type == "elevator"
            and cabin.params.get("state", "idle") != "moving"
        )

    def _eligible(self, actor: ClientConnection, peer: ClientConnection) -> bool:
        return (
            actor.authenticated
            and not actor.revoked
            and peer.id != actor.id
            and peer.authenticated
            and peer.world_ready
            and not peer.revoked
            and dist((actor.x, actor.y, actor.z), (peer.x, peer.y, peer.z))
            <= self.server.hearing_radius
            and (
                client_acoustic_zone_id(actor) == client_acoustic_zone_id(peer)
                or (self._zone_connects(actor) and self._zone_connects(peer))
            )
        )

    def voice(
        self, actor: ClientConnection, event: object
    ) -> VoiceSubscriptionsPacket | None:
        """Publish eligible peers independently of walls and personal audio gain."""
        excluded = event.id if isinstance(event, UserLeftPacket) else None
        if excluded:
            self._audiences.pop(excluded, None)
        previous = self._audiences.get(actor.id)
        if isinstance(event, ItemUpsertPacket) and event.item.type != "elevator":
            return None
        if previous is not None and isinstance(event, UserLeftPacket):
            audience = previous - {event.id}
        elif (
            previous is not None
            and isinstance(
                event, (BroadcastPositionPacket, BroadcastTeleportCompletePacket)
            )
            and event.id != actor.id
        ):
            # Only one speaker moved. Recheck that pair instead of every pair
            # for every listener receiving the same broadcast.
            if self._source_event is not event:
                self._source_event = event
                self._source_peer = next(
                    (
                        peer
                        for peer in self.server.clients.values()
                        if peer.id == event.id
                    ),
                    None,
                )
            eligible = self._source_peer is not None and self._eligible(
                actor, self._source_peer
            )
            if eligible == (event.id in previous):
                return None
            audience = previous | {event.id} if eligible else previous - {event.id}
        else:
            audience = frozenset(
                peer.id
                for peer in self.server.clients.values()
                if peer.id != excluded and self._eligible(actor, peer)
            )
        if self._audiences.get(actor.id) == audience and not isinstance(
            event, (WelcomePacket, WorldRestoredPacket)
        ):
            return None
        self._audiences[actor.id] = audience
        return VoiceSubscriptionsPacket(peerIds=sorted(audience))

    def movement(
        self, actor: ClientConnection, event: object
    ) -> MovementCuePacket | None:
        """Resolve one cue per accepted landing, suppressing repeated placements."""
        if isinstance(event, UserLeftPacket):
            self._positions.pop(event.id, None)
            self._positions.get(actor.id, {}).pop(event.id, None)
            return None
        if isinstance(event, (WelcomePacket, WorldRestoredPacket)):
            self._positions[actor.id] = {
                peer.id: (peer.x, peer.y, peer.z)
                for peer in self.server.clients.values()
            }
            self._positions[actor.id][actor.id] = (actor.x, actor.y, actor.z)
            return None
        if not isinstance(
            event, (BroadcastPositionPacket, BroadcastTeleportCompletePacket)
        ):
            return None
        positions = self._positions.setdefault(actor.id, {})
        position = (event.x, event.y, event.z)
        previous = positions.get(event.id)
        positions[event.id] = position
        if (
            previous is None
            or previous == position
            or event.acousticZoneId.startswith("elevator:")
        ):
            return None
        belt = self.server.travelator_service.at(*position)
        entrance = bool(belt and (event.x, event.y) == (belt.startX, belt.startY))
        if entrance:
            sounds = ["/sounds/travelator_entrance.ogg"]
        elif isinstance(event, BroadcastPositionPacket) and event.movement == "walk":
            platform = self.server.platform_service.platform_at(*position)
            selected = platform.footstepSet if platform else "default"
            sets = self.server.platform_service.footstep_sets
            samples = next(
                (entry.urls for entry in sets if entry.id == selected and entry.urls),
                None,
            )
            sounds = (
                samples
                or next(
                    (
                        entry.urls
                        for entry in sets
                        if entry.id == "default" and entry.urls
                    ),
                    None,
                )
                or ["/sounds/steps/default/step-1.ogg"]
            )
        else:
            return None
        return MovementCuePacket(
            id=event.id,
            kind="entrance" if entrance else "step",
            sounds=sounds,
            x=event.x,
            y=event.y,
            z=event.z,
            acousticZoneId=event.acousticZoneId,
        )
