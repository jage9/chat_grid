"""Playback-owned acoustic leases; pending admission alone has a bounded expiry."""

from __future__ import annotations

from collections import OrderedDict
from dataclasses import dataclass, field
from typing import TYPE_CHECKING

from .client import ClientConnection
from .acoustics import AcousticPoint
from .protocol_models.audio import (
    ItemClockAnnouncePacket,
    ItemUseSoundPacket,
    WorldAcousticSource,
    WorldSoundPacket,
    WorldSoundEvent,
    WorldSoundInterestPacket,
    WorldSoundInterestResultPacket,
)
from .protocol_models.session import UserLeftPacket, WelcomePacket, WorldRestoredPacket
from .spatial_volumes import Bounds
from .acoustic_zones import acoustic_point, adjacent_wall_cell
from .world_audio_sources import (
    WorldAudioSource,
    item_source_bounds,
    item_sources,
    sound_source_id,
    expanded,
)

if TYPE_CHECKING:
    from .server import SignalingServer

MAX_ISSUED = 4096
PENDING_SECONDS = 60


@dataclass
class _Ticket:
    source: WorldAudioSource
    expires_at: int
    initial_plan: WorldAcousticSource | None = None


@dataclass
class _Session:
    client: ClientConnection
    pending: OrderedDict[str, _Ticket] = field(default_factory=OrderedDict)
    active: dict[str, _Ticket] = field(default_factory=dict)


class TransientAcoustics:
    """Authorize only server-issued playback IDs and never age-evict active audio."""

    EVENTS = (ItemUseSoundPacket, ItemClockAnnouncePacket, WorldSoundPacket)

    def __init__(self, server: SignalingServer) -> None:
        """Bind the world projection while keeping lease ownership per connection."""
        self.server = server
        self.sessions: dict[str, _Session] = {}

    def _session(self, client: ClientConnection) -> _Session:
        session = self.sessions.get(client.id)
        if session is None or session.client is not client:
            if session is not None:
                self.server.world_acoustics.drop_listener(client.id)
            session = _Session(client)
            self.sessions[client.id] = session
        return session

    def release_session(self, client: ClientConnection) -> None:
        """Release issued and active resources even when the departing session was last."""
        session = self.sessions.get(client.id)
        if session is not None and session.client is not client:
            return
        if session is not None and session.client is client:
            del self.sessions[client.id]
        if self.server.world_acoustics.listeners.get(client.id) is client:
            self.server.world_acoustics.drop_listener(client.id)

    def _expire_pending(self, session: _Session) -> None:
        now = self.server.item_service.now_ms()
        while session.pending:
            identity, ticket = next(iter(session.pending.items()))
            if ticket.expires_at > now:
                break
            del session.pending[identity]

    def recipients(self, event: object) -> list[ClientConnection]:
        """Use indexed geometry at emission; queued writes still recheck eligibility."""
        if not isinstance(
            event, (ItemUseSoundPacket, ItemClockAnnouncePacket, WorldSoundPacket)
        ):
            raise TypeError("Sound recipient selection requires a sound event.")
        source = self._source(None, event)
        bounds = source.bounds
        if isinstance(event, WorldSoundPacket) and event.doorOrientation:
            # A door chooses its near-side point separately for each listener.
            bounds = Bounds(
                bounds.min_x - (event.doorOrientation == "vertical"),
                bounds.min_y - (event.doorOrientation == "horizontal"),
                bounds.min_z,
                bounds.max_x,
                bounds.max_y,
                bounds.max_z,
            )
        nearby = self.server.world_acoustics.listener_candidates(
            expanded(bounds, source.radius)
        )
        # Admission stays reserved through Welcome projections, even after promotion.
        nearby.extend(self.server.delivery.pending_admissions.values())
        if isinstance(event, WorldSoundPacket) and event.actorId:
            actor = self.server.world_acoustics.listeners.get(event.actorId)
            if actor is not None:
                nearby.append(actor)
        result = []
        seen: set[int] = set()
        for client in nearby:
            if id(client) in seen:
                continue
            seen.add(id(client))
            if not client.authenticated or client.revoked or client.session_replaced:
                continue
            if isinstance(event, WorldSoundPacket) and event.actorId == client.id:
                result.append(client)
                continue
            placement = (
                self._source(client, event)
                if isinstance(event, WorldSoundPacket) and event.doorOrientation
                else source
            )
            if (
                placement.admission_point(
                    acoustic_point(client, self.server.incline_service)
                )
                is not None
            ):
                result.append(client)
        return result

    def decorate(self, client: ClientConnection, event: object) -> object | None:
        """Attach initial plans and skip out-of-range deliveries."""
        if not isinstance(
            event, (ItemUseSoundPacket, ItemClockAnnouncePacket, WorldSoundPacket)
        ):
            return event
        session = self._session(client)
        self._expire_pending(session)
        # Actor feedback is device-local and cannot own a world-spatial lease.
        local = isinstance(event, WorldSoundPacket) and event.actorId == client.id
        if (
            local
            and client.authenticated
            and client.world_ready
            and not client.revoked
            and not client.session_replaced
        ):
            source_point = AcousticPoint(
                event.x, event.y, event.z, event.acousticZoneId
            )
            return event.model_copy(
                update={
                    "acousticAdmission": "denied",
                    "acousticPlan": None,
                    "sourceEnvironmentId": self.server.world_acoustics.environment_id(
                        source_point
                    ),
                    "listenerEnvironmentId": self.server.world_acoustics.environment_id(
                        acoustic_point(client, self.server.incline_service)
                    ),
                }
            )
        if (
            not client.authenticated
            or not client.world_ready
            or client.revoked
            or client.session_replaced
            or local
        ):
            return event.model_copy(
                update={"acousticAdmission": "denied", "acousticPlan": None}
            )
        existing = session.active.get(event.playbackId) or session.pending.get(
            event.playbackId
        )
        if existing is not None:
            listener = acoustic_point(client, self.server.incline_service)
            source = existing.source
            position = source.admission_point(listener)
            if position is None:
                return None
            plan = self.server.world_acoustics.initial_plan(
                listener, source.id, position
            )
            return event.model_copy(
                update={"acousticAdmission": "accepted", "acousticPlan": plan}
            )
        if len(session.pending) + len(session.active) >= MAX_ISSUED:
            if (
                self._source(client, event).admission_point(
                    acoustic_point(client, self.server.incline_service)
                )
                is None
            ):
                return None
            return event.model_copy(
                update={"acousticAdmission": "denied", "acousticPlan": None}
            )
        source = self._source(client, event)
        listener = acoustic_point(client, self.server.incline_service)
        position = source.admission_point(listener)
        if position is None:
            return None
        plan = self.server.world_acoustics.initial_plan(listener, source.id, position)
        if not isinstance(event, WorldSoundPacket):
            # Item geometry may span floors or tiles. Freeze its chosen point for the lease.
            x, y, z = position.x, position.y, position.z
            source = WorldAudioSource(
                source.id,
                source.owner_id,
                Bounds(x, y, z, x, y, z),
                source.radius,
                zone_id=position.acoustic_zone_id,
            )
        session.pending[event.playbackId] = _Ticket(
            source, self.server.item_service.now_ms() + PENDING_SECONDS * 1000
        )
        return event.model_copy(
            update={"acousticAdmission": "accepted", "acousticPlan": plan}
        )

    def _source(
        self,
        client: ClientConnection | None,
        event: ItemUseSoundPacket | ItemClockAnnouncePacket | WorldSoundPacket,
    ) -> WorldAudioSource:
        x, y, z = event.x, event.y, event.z
        if (
            isinstance(event, WorldSoundPacket)
            and event.doorOrientation
            and client is not None
        ):
            listener_x, listener_y, _ = self.server.incline_service.spatial_position(
                client
            )
            if event.doorOrientation == "horizontal":
                y = adjacent_wall_cell(y, listener_y)
            else:
                x = adjacent_wall_cell(x, listener_x)
        radius = float(event.range or self.server.hearing_radius)
        bounds = Bounds(x, y, z, x, y, z)
        zone: str | None = event.acousticZoneId
        if isinstance(event, (ItemUseSoundPacket, ItemClockAnnouncePacket)):
            item = self.server.items.get(event.itemId)
            if item is not None and not item.carrierId:
                # Source-owned zones (cabins) publish their own precise event placement.
                owns_zone = any(
                    source.enclosure is not None for source in item_sources(item)
                )
                if not owns_zone:
                    bounds = item_source_bounds(item)
                    zone = None
        return WorldAudioSource(
            sound_source_id(event.playbackId),
            event.playbackId,
            bounds,
            radius,
            zone,
        )

    def delivery_result(
        self, client: ClientConnection, event: object, delivered: bool
    ) -> None:
        """Remember the delivered inline plan or discard a failed pending ticket."""
        if (
            not isinstance(event, WorldSoundEvent)
            or event.acousticAdmission != "accepted"
        ):
            return
        session = self.sessions.get(client.id)
        if session is None or session.client is not client:
            return
        ticket = session.pending.get(event.playbackId)
        if ticket is None:
            return
        if not delivered:
            session.pending.pop(event.playbackId)
        elif ticket.initial_plan is None:
            # The browser can retain the first plan when it receives duplicate events.
            ticket.initial_plan = event.acousticPlan

    def commit(self, event: object) -> None:
        """Abandon retired playback leases before deriving recipient state."""
        if isinstance(event, WorldRestoredPacket):
            self.sessions.clear()
        elif isinstance(event, UserLeftPacket):
            self.sessions.pop(event.id, None)

    def project_cleanup(self, client: ClientConnection, event: object) -> None:
        """Clear a prior connection's playback ownership on a new welcome."""
        if isinstance(event, WelcomePacket):
            session = self.sessions.get(client.id)
            if session is not None and session.client is not client:
                self.sessions.pop(client.id, None)

    async def handle(
        self, client: ClientConnection, packet: WorldSoundInterestPacket
    ) -> None:
        """Claim before decoding and notify the browser only when a begin is denied."""
        session = self.sessions.get(client.id)
        if (
            client.authenticated
            and client.world_ready
            and not client.revoked
            and not client.session_replaced
            and session is not None
            and session.client is client
            and self.server.clients.get(client.websocket) is client
        ):
            self._expire_pending(session)
            if packet.action == "release":
                session.pending.pop(packet.playbackId, None)
                ticket = session.active.pop(packet.playbackId, None)
                if ticket is not None:
                    await self.server.delivery.send(
                        client,
                        self.server.world_acoustics.release_private(
                            client, ticket.source.id
                        ),
                    )
                return
            if packet.playbackId in session.active:
                return
            ticket = session.pending.pop(packet.playbackId, None)
            if ticket is not None:
                initial_plan = ticket.initial_plan
                ticket.initial_plan = None
                session.active[packet.playbackId] = ticket
                self.server.world_acoustics.begin_private(client, ticket.source)
                projected = self.server.world_acoustics.project(
                    client, packet, delivered_plan=initial_plan
                )
                if projected is not None:
                    await self.server.delivery.send(client, projected)
                return
        if packet.action == "begin":
            await self.server.delivery.send(
                client,
                WorldSoundInterestResultPacket(
                    playbackId=packet.playbackId, action="begin", accepted=False
                ),
            )
