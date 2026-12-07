"""Playback-owned acoustic leases; pending admission alone has a bounded expiry."""

from __future__ import annotations

from collections import OrderedDict
from dataclasses import dataclass, field
from typing import TYPE_CHECKING
from weakref import ref, ReferenceType

from .client import ClientConnection
from .acoustics import AcousticPoint
from .protocol_models.audio import (
    ItemClockAnnouncePacket,
    ItemUseSoundPacket,
    WorldSoundPacket,
    WorldSoundEvent,
    WorldSoundInterestPacket,
    WorldSoundInterestResultPacket,
)
from .protocol_models.session import UserLeftPacket, WelcomePacket, WorldRestoredPacket
from .spatial_volumes import Bounds
from .voice_acoustics import acoustic_point
from .world_audio_sources import (
    WorldAudioSource,
    item_source_bounds,
    item_sources,
    sound_source_id,
)

if TYPE_CHECKING:
    from .server import SignalingServer

MAX_ISSUED = 4096
PENDING_SECONDS = 60


@dataclass
class _Ticket:
    source: WorldAudioSource
    expires_at: int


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
        self._restore_event: ReferenceType[WorldRestoredPacket] | None = None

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

    def decorate(self, client: ClientConnection, event: object) -> object:
        """Attach the first plan before sending; deny new admission at the lease budget."""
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
                        source_point, event
                    ),
                    "listenerEnvironmentId": self.server.world_acoustics.environment_id(
                        acoustic_point(client), event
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
            plan = self.server.world_acoustics.initial_plan(
                client, existing.source, event
            )
            return event.model_copy(
                update={"acousticAdmission": "accepted", "acousticPlan": plan}
            )
        if len(session.pending) + len(session.active) >= MAX_ISSUED:
            return event.model_copy(
                update={"acousticAdmission": "denied", "acousticPlan": None}
            )
        source = self._source(client, event)
        if source.admission_point(acoustic_point(client)) is None:
            return event.model_copy(
                update={"acousticAdmission": "denied", "acousticPlan": None}
            )
        plan = self.server.world_acoustics.initial_plan(client, source, event)
        # Nearest item/door placement is resolved once, just as the previous sample startup.
        source = WorldAudioSource(
            source.id,
            source.owner_id,
            Bounds(plan.x, plan.y, plan.z, plan.x, plan.y, plan.z),
            source.radius,
            zone_id=plan.acousticZoneId,
        )
        session.pending[event.playbackId] = _Ticket(
            source, self.server.item_service.now_ms() + PENDING_SECONDS * 1000
        )
        return event.model_copy(
            update={"acousticAdmission": "accepted", "acousticPlan": plan}
        )

    def _source(
        self,
        client: ClientConnection,
        event: ItemUseSoundPacket | ItemClockAnnouncePacket | WorldSoundPacket,
    ) -> WorldAudioSource:
        x, y, z = event.x, event.y, event.z
        if isinstance(event, WorldSoundPacket):
            if event.doorOrientation == "horizontal" and client.y < y:
                y -= 1
            elif event.doorOrientation == "vertical" and client.x < x:
                x -= 1
        radius = float(event.range or self.server.hearing_radius)
        bounds = Bounds(x, y, z, x, y, z)
        floors: tuple[float, ...] = ()
        zone: str | None = event.acousticZoneId
        if isinstance(event, (ItemUseSoundPacket, ItemClockAnnouncePacket)):
            item = self.server.items.get(event.itemId)
            if item is not None and not item.carrierId:
                # Source-owned zones (cabins) publish their own precise event placement.
                owns_zone = any(
                    source.provides_acoustic_zone for source in item_sources(item)
                )
                if not owns_zone:
                    bounds, floors = item_source_bounds(item)
                    zone = None
        return WorldAudioSource(
            sound_source_id(event.playbackId),
            event.playbackId,
            bounds,
            radius,
            floors,
            zone,
        )

    def delivery_result(
        self, client: ClientConnection, event: object, delivered: bool
    ) -> None:
        """A failed write cannot leave an unclaimable pending ticket behind."""
        if not delivered and isinstance(event, WorldSoundEvent):
            self._session(client).pending.pop(event.playbackId, None)

    def project_cleanup(self, client: ClientConnection, event: object) -> None:
        """Abandon session/world leases when playback is torn down by lifecycle events."""
        if isinstance(event, WorldRestoredPacket) and (
            self._restore_event is None or self._restore_event() is not event
        ):
            self._restore_event = ref(event)
            self.sessions.clear()
        elif isinstance(event, WelcomePacket):
            session = self.sessions.get(client.id)
            if session is not None and session.client is not client:
                self.sessions.pop(client.id, None)
        elif isinstance(event, UserLeftPacket):
            self.sessions.pop(event.id, None)

    async def handle(
        self, client: ClientConnection, packet: WorldSoundInterestPacket
    ) -> None:
        """Claim without a startup roundtrip; release idempotently at playback completion."""
        session = self.sessions.get(client.id)
        accepted = False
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
                accepted = True
            elif packet.playbackId in session.active:
                accepted = True
            else:
                ticket = session.pending.pop(packet.playbackId, None)
                if ticket is not None:
                    session.active[packet.playbackId] = ticket
                    self.server.world_acoustics.begin_private(client, ticket.source)
                    projected = self.server.world_acoustics.project(client, packet)
                    if projected is not None:
                        await self.server.delivery.send(client, projected)
                    accepted = True
        await self.server.delivery.send(
            client,
            WorldSoundInterestResultPacket(
                playbackId=packet.playbackId, action=packet.action, accepted=accepted
            ),
        )
