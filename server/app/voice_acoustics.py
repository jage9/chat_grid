"""Project microphone paths from the same acoustic rules used by world listeners."""

from __future__ import annotations

from dataclasses import dataclass
from typing import TYPE_CHECKING

from .acoustic_zones import acoustic_point, fractional_position
from .acoustic_environments import ENVIRONMENT_EVENTS
from .acoustics import AcousticEvaluator, AcousticPlan, AcousticPoint
from .client import ClientConnection
from .spatial_volumes import Bounds, SpatialVolumes
from .protocol_models.player import (
    BroadcastPositionPacket,
    BroadcastTeleportCompletePacket,
)
from .protocol_models.builder import ElevatorRemovePacket, ElevatorUpsertPacket
from .protocol_models.items import (
    ItemUpsertPacket,
    ItemRemovePacket,
)
from .protocol_models.builder import StructureUpsertPacket, StructureRemovePacket
from .protocol_models.session import UserLeftPacket, WelcomePacket, WorldRestoredPacket
from .protocol_models.audio import (
    VoiceAcousticBarrier,
    VoiceAcousticSource,
    VoiceAcousticsPacket,
)

if TYPE_CHECKING:
    from .server import SignalingServer


@dataclass
class _Path:
    points: tuple[AcousticPoint, AcousticPoint]
    plan: AcousticPlan
    connected: bool


class VoiceAcoustics:
    """Cache reciprocal paths while each recipient receives its current full snapshot."""

    def __init__(self, server: SignalingServer) -> None:
        """Bind a world and avoid tracing unchanged links again during movement fanout."""
        self.server = server
        self._evaluator: AcousticEvaluator | None = None
        self._sampled_at = 0
        self._paths: dict[str, dict[str, _Path]] = {}
        self._geometry_revision = 0
        self._projected_geometry: dict[str, int] = {}
        self._snapshots: dict[str, tuple] = {}
        self._volumes: SpatialVolumes[str] = SpatialVolumes()
        self._peers: dict[str, ClientConnection] = {}
        self._indexed_radius: float | None = None
        self._roster_size = -1
        self._environment_recipients: set[str] = set()
        self._projected_pa: dict[str, int] = {}

    def _active(self, client: ClientConnection) -> bool:
        return (
            client.authenticated
            and client.world_ready
            and not client.revoked
            and not client.session_replaced
        )

    def _index_peer(self, peer: ClientConnection) -> None:
        radius = self.server.hearing_radius
        x, y, z = self.server.incline_service.spatial_position(peer)
        self._volumes.upsert(
            peer.id,
            Bounds(
                x - radius,
                y - radius,
                z - radius,
                x + radius,
                y + radius,
                z + radius,
            ),
        )

    def _remove_path(self, first: str, second: str) -> None:
        for owner, other in ((first, second), (second, first)):
            paths = self._paths.get(owner)
            if paths is None:
                continue
            paths.pop(other, None)
            if not paths:
                self._paths.pop(owner)

    def _prune_moved_peer(self, peer: ClientConnection) -> None:
        point = acoustic_point(peer, self.server.incline_service)
        for identity in tuple(self._paths.get(peer.id, ())):
            other = self._peers.get(identity)
            if other is None or not AcousticEvaluator.in_hearing_range(
                point,
                acoustic_point(other, self.server.incline_service),
                self.server.hearing_radius,
            ):
                self._remove_path(peer.id, identity)

    def _update_candidates(self, event: object) -> None:
        radius_changed = self._indexed_radius != self.server.hearing_radius
        if radius_changed:
            self._paths.clear()
        if (
            self._roster_size != len(self.server.clients)
            or radius_changed
            or isinstance(event, WorldRestoredPacket)
        ):
            self._peers = {peer.id: peer for peer in self.server.clients.values()}
            self._volumes.clear()
            for peer in self._peers.values():
                self._index_peer(peer)
            self._roster_size = len(self._peers)
            self._indexed_radius = self.server.hearing_radius
        if isinstance(
            event, (BroadcastPositionPacket, BroadcastTeleportCompletePacket)
        ):
            moved_peer = self._peers.get(event.id)
            if moved_peer is not None:
                self._index_peer(moved_peer)
                self._prune_moved_peer(moved_peer)
        elif isinstance(event, UserLeftPacket):
            self._peers.pop(event.id, None)
            self._volumes.remove(event.id)

    def commit(self, event: object) -> None:
        """Invalidate shared paths before recipients write their triggering packets."""
        self._update_candidates(event)
        pa = self.server.pa_system
        pa.invalidate()
        if isinstance(event, ItemUpsertPacket):
            pa.item_changed(event.item.id)
        elif isinstance(event, ItemRemovePacket):
            pa.item_changed(event.itemId)
        elif isinstance(event, WorldRestoredPacket):
            pa.reset_index()
        world = self.server.world_acoustics
        if isinstance(event, ENVIRONMENT_EVENTS):
            for bounds in world.changed_environment_bounds():
                self._environment_recipients.update(self._volumes.intersecting(bounds))
        if world.changed_enclosure_zones() or isinstance(
            event, (StructureUpsertPacket, StructureRemovePacket, WorldRestoredPacket)
        ):
            self._evaluator = None
            self._paths.clear()
            self._geometry_revision += 1
        if isinstance(event, UserLeftPacket):
            for identity in tuple(self._paths.get(event.id, ())):
                self._remove_path(event.id, identity)
            self._snapshots.pop(event.id, None)
            self._projected_geometry.pop(event.id, None)
            self._projected_pa.pop(event.id, None)
            self._environment_recipients.discard(event.id)

    def _current_evaluator(self) -> AcousticEvaluator:
        if self._evaluator is None:
            self._sampled_at, enclosures = (
                self.server.world_acoustics.sample_enclosures()
            )
            self._evaluator = AcousticEvaluator(
                self.server.structure_service, enclosures
            )
        return self._evaluator

    def _path(
        self,
        first: ClientConnection,
        second: ClientConnection,
        evaluator: AcousticEvaluator,
    ) -> _Path | None:
        left, right = sorted((first, second), key=lambda client: client.id)
        points = (
            acoustic_point(left, self.server.incline_service),
            acoustic_point(right, self.server.incline_service),
        )
        if not evaluator.in_hearing_range(
            points[0], points[1], self.server.hearing_radius
        ):
            self._remove_path(left.id, right.id)
            return None
        cached = self._paths.get(left.id, {}).get(right.id)
        if cached is None or cached.points != points:
            plan = evaluator.plan(*points)
            cached = _Path(points, plan, plan.can_transmit)
            self._paths.setdefault(left.id, {})[right.id] = cached
            self._paths.setdefault(right.id, {})[left.id] = cached
        return cached if cached.connected else None

    def snapshot(self, listener: ClientConnection) -> VoiceAcousticsPacket:
        """Return eligible sources and listeners, with timelines for local interpolation."""
        self._update_candidates(None)
        evaluator = self._current_evaluator()
        sources: list[VoiceAcousticSource] = []
        allowed: list[str] = []
        can_publish = self.server._client_has_permission(listener, "voice.send")
        elapsed = max(0, self.server.item_service.now_ms() - self._sampled_at)
        for identity in sorted(
            self._volumes.at(*self.server.incline_service.spatial_position(listener))
        ):
            peer = self._peers[identity]
            if peer.id == listener.id or not self._active(peer):
                continue
            path = self._path(listener, peer, evaluator)
            if path is None or not path.connected:
                continue
            if can_publish:
                allowed.append(peer.id)
            if not self.server._client_has_permission(peer, "voice.send"):
                continue
            barriers = []
            for barrier in path.plan.barriers:
                phase = barrier.phase
                if phase is not None:
                    phase = phase.model_copy(
                        update={"elapsedMs": phase.elapsedMs + elapsed}
                    )
                barriers.append(
                    VoiceAcousticBarrier(
                        soundTransmission=barrier.sound_transmission,
                        occlusionLowpassHz=barrier.occlusion_lowpass_hz,
                        strength=barrier.strength,
                        phase=phase,
                    )
                )
            point = acoustic_point(peer, self.server.incline_service)
            sources.append(
                VoiceAcousticSource(
                    id=peer.id,
                    position=fractional_position(peer, point),
                    sourceEnvironmentId=self.server.world_acoustics.environment_id(
                        point
                    ),
                    listenerEnvironmentId=self.server.world_acoustics.environment_id(
                        acoustic_point(listener, self.server.incline_service)
                    ),
                    gain=path.plan.walls.gain,
                    lowpassHz=path.plan.walls.lowpass_hz,
                    barriers=barriers,
                )
            )
        pa = self.server.pa_system
        if can_publish:
            # Everyone the PA carries this talker to, besides direct listeners.
            allowed = sorted(
                set(allowed)
                | {
                    identity
                    for identity in pa.listeners_of(listener)
                    if identity != listener.id
                    and (reached := self._peers.get(identity)) is not None
                    and self._active(reached)
                }
            )
        return VoiceAcousticsPacket(
            sources=sources,
            allowedListenerIds=allowed,
            paRoutes=[
                route
                for route in pa.routes_for(listener)
                if (talker := self._peers.get(route.talkerId)) is not None
                and self._active(talker)
            ],
        )

    def project(
        self, listener: ClientConnection, event: object
    ) -> VoiceAcousticsPacket | None:
        """Publish only changed authoritative paths after their triggering world event."""
        if not self.server.livekit_enabled or not self._active(listener):
            return None
        pending_geometry = (
            self._projected_geometry.get(listener.id) != self._geometry_revision
        )
        pending_environment = listener.id in self._environment_recipients
        # A microphone or speaker edit can change PA routes without moving anyone.
        pending_pa = (
            self._projected_pa.get(listener.id) != self.server.pa_system.revision
        )
        if (
            isinstance(
                event,
                ENVIRONMENT_EVENTS
                + (
                    ItemUpsertPacket,
                    ItemRemovePacket,
                    ElevatorUpsertPacket,
                    ElevatorRemovePacket,
                ),
            )
            and not pending_geometry
            and not pending_environment
            and not pending_pa
        ):
            return None
        packet = self.snapshot(listener)
        self._projected_pa[listener.id] = self.server.pa_system.revision
        self._projected_geometry[listener.id] = self._geometry_revision
        self._environment_recipients.discard(listener.id)
        value = (
            tuple(packet.allowedListenerIds),
            tuple(
                (
                    source.id,
                    source.position,
                    source.sourceEnvironmentId,
                    source.listenerEnvironmentId,
                    source.gain,
                    source.lowpassHz,
                    tuple(
                        (
                            barrier.soundTransmission,
                            barrier.occlusionLowpassHz,
                            barrier.strength,
                            (
                                barrier.phase.id,
                                barrier.phase.state,
                                barrier.phase.durationMs,
                            )
                            if barrier.phase is not None
                            else None,
                        )
                        for barrier in source.barriers
                    ),
                )
                for source in packet.sources
            ),
            tuple(
                (route.talkerId, route.sourceId, route.gain)
                for route in packet.paRoutes
            ),
        )
        force_refresh = isinstance(event, (WelcomePacket, WorldRestoredPacket))
        if self._snapshots.get(listener.id) == value and not force_refresh:
            return None
        self._snapshots[listener.id] = value
        return packet
