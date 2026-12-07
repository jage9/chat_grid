"""Project microphone paths from the same acoustic rules used by world listeners."""

from __future__ import annotations

from dataclasses import dataclass
from typing import TYPE_CHECKING

from .acoustic_zones import client_acoustic_zone_id
from .acoustic_environments import ENVIRONMENT_EVENTS
from .acoustics import AcousticEvaluator, AcousticPlan, AcousticPoint
from .client import ClientConnection
from .spatial_volumes import Bounds, SpatialVolumes
from .protocol_models.player import (
    BroadcastPositionPacket,
    BroadcastTeleportCompletePacket,
)
from .protocol_models.items import (
    ItemUpsertPacket,
    ItemRemovePacket,
    ItemElevatorStatusPacket,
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


def acoustic_point(client: ClientConnection) -> AcousticPoint:
    """Resolve a connected microphone or listener to its canonical acoustic placement."""
    return AcousticPoint(client.x, client.y, client.z, client_acoustic_zone_id(client))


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
        self._paths: dict[tuple[str, str], _Path] = {}
        self._event: object | None = None
        self._snapshots: dict[str, tuple] = {}
        self._volumes: SpatialVolumes[str] = SpatialVolumes()
        self._peers: dict[str, ClientConnection] = {}
        self._indexed_radius: float | None = None
        self._roster_size = -1
        self._environment_recipients: set[str] = set()
        self._elevator_ids = {
            item.id for item in server.items.values() if item.type == "elevator"
        }

    def _active(self, client: ClientConnection) -> bool:
        return (
            client.authenticated
            and client.world_ready
            and not client.revoked
            and not client.session_replaced
        )

    def _index_peer(self, peer: ClientConnection) -> None:
        radius = self.server.hearing_radius
        self._volumes.upsert(
            peer.id,
            Bounds(
                peer.x - radius,
                peer.y - radius,
                peer.z - radius,
                peer.x + radius,
                peer.y + radius,
                peer.z + radius,
            ),
        )

    def _update_candidates(self, event: object) -> None:
        if (
            self._roster_size != len(self.server.clients)
            or self._indexed_radius != self.server.hearing_radius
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
        elif isinstance(event, UserLeftPacket):
            self._peers.pop(event.id, None)
            self._volumes.remove(event.id)

    def _prepare(self, event: object) -> AcousticEvaluator:
        if self._event is not event:
            self._event = event
            self._update_candidates(event)
            if isinstance(event, ENVIRONMENT_EVENTS):
                self._environment_recipients = set().union(
                    *(
                        self._volumes.intersecting(bounds)
                        for bounds in self.server.world_acoustics.changed_environment_bounds(
                            event
                        )
                    )
                )
            # Position updates change only paths touching the moved identity.
            # World and cabin edits can change every path.
            if isinstance(
                event,
                (
                    StructureUpsertPacket,
                    StructureRemovePacket,
                    ItemUpsertPacket,
                    ItemRemovePacket,
                    ItemElevatorStatusPacket,
                    WorldRestoredPacket,
                ),
            ):
                self._evaluator = None
                self._paths.clear()
                self._elevator_ids = {
                    item.id
                    for item in self.server.items.values()
                    if item.type == "elevator"
                }
            if isinstance(event, UserLeftPacket):
                self._paths = {
                    ids: path
                    for ids, path in self._paths.items()
                    if event.id not in ids
                }
                self._snapshots.pop(event.id, None)
        if self._evaluator is None:
            self._evaluator = AcousticEvaluator(
                self.server.structure_service,
                self.server.items,
                self.server.item_runtime.acoustic_phase,
            )
            self._sampled_at = self.server.item_service.now_ms()
        return self._evaluator

    def _path(
        self,
        first: ClientConnection,
        second: ClientConnection,
        evaluator: AcousticEvaluator,
    ) -> _Path | None:
        left, right = sorted((first, second), key=lambda client: client.id)
        key = (left.id, right.id)
        points = (acoustic_point(left), acoustic_point(right))
        if not evaluator.in_hearing_range(
            points[0], points[1], self.server.hearing_radius
        ):
            return None
        cached = self._paths.get(key)
        if cached is None or cached.points != points:
            plan = evaluator.plan(*points)
            cached = _Path(points, plan, plan.can_transmit)
            self._paths[key] = cached
        return cached if cached.connected else None

    def snapshot(
        self, listener: ClientConnection, event: object
    ) -> VoiceAcousticsPacket:
        """Return eligible sources and listeners, with timelines for local interpolation."""
        evaluator = self._prepare(event)
        sources: list[VoiceAcousticSource] = []
        allowed: list[str] = []
        can_publish = self.server._client_has_permission(listener, "voice.send")
        elapsed = max(0, self.server.item_service.now_ms() - self._sampled_at)
        for identity in sorted(self._volumes.at(listener.x, listener.y, listener.z)):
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
            sources.append(
                VoiceAcousticSource(
                    id=peer.id,
                    sourceEnvironmentId=self.server.world_acoustics.environment_id(
                        acoustic_point(peer), event
                    ),
                    listenerEnvironmentId=self.server.world_acoustics.environment_id(
                        acoustic_point(listener), event
                    ),
                    gain=path.plan.walls.gain,
                    lowpassHz=path.plan.walls.lowpass_hz,
                    barriers=barriers,
                )
            )
        return VoiceAcousticsPacket(sources=sources, allowedListenerIds=allowed)

    def project(
        self, listener: ClientConnection, event: object
    ) -> VoiceAcousticsPacket | None:
        """Publish only changed authoritative paths after their triggering world event."""
        if not self.server.livekit_enabled or not self._active(listener):
            return None
        if isinstance(event, ENVIRONMENT_EVENTS):
            self._prepare(event)
            if listener.id not in self._environment_recipients:
                return None
        if self._event is not event:
            if (
                isinstance(event, ItemUpsertPacket)
                and event.item.type != "elevator"
                and event.item.id not in self._elevator_ids
            ):
                return None
            if (
                isinstance(event, ItemRemovePacket)
                and event.itemId not in self._elevator_ids
            ):
                return None
        packet = self.snapshot(listener, event)
        value = (
            tuple(packet.allowedListenerIds),
            tuple(
                (
                    source.id,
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
        )
        force_refresh = isinstance(
            event, (WelcomePacket, WorldRestoredPacket, ItemElevatorStatusPacket)
        )
        if self._snapshots.get(listener.id) == value and not force_refresh:
            return None
        self._snapshots[listener.id] = value
        return packet
