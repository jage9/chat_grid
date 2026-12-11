"""Incremental continuous world-audio plans, independent of microphone authorization."""

from __future__ import annotations

from collections.abc import Iterable
from dataclasses import dataclass, field, replace
from math import ceil, dist
from typing import TYPE_CHECKING
from weakref import ReferenceType, ref

from .acoustics import AcousticEvaluator, AcousticPlan, AcousticPoint, EnclosurePlan
from .acoustic_environments import (
    EnvironmentIndex,
    ENVIRONMENT_EVENTS,
    platform_environment,
    region_environment,
    environment_event,
)
from .acoustic_zones import acoustic_point, floor_acoustic_zone_id
from .client import ClientConnection
from .protocol_models.builder import (
    AmbianceRemovePacket,
    AmbianceUpsertPacket,
    StructureRemovePacket,
    StructureUpsertPacket,
)
from .protocol_models.player import (
    BroadcastPositionPacket,
    BroadcastTeleportCompletePacket,
)
from .protocol_models.builder import ElevatorRemovePacket, ElevatorUpsertPacket
from .protocol_models.items import (
    ItemRemovePacket,
    ItemUpsertPacket,
    WorldItem,
)
from .protocol_models.session import UserLeftPacket, WelcomePacket, WorldRestoredPacket
from .protocol_models.audio import (
    VoiceAcousticBarrier,
    WorldAcousticSource,
    WorldAcousticsPacket,
    AudioListenerContext,
    AudioListenerPosition,
)
from .protocol_models.spaces import (
    ElevatorPositionPacket,
    ElevatorStatusPacket,
    WallStructure,
)
from .spatial_volumes import Bounds, SpatialVolumes
from .world_audio_sources import (
    WorldAudioCatalog,
    WorldAudioSource,
    ambiance_source,
    elevator_sources,
    expanded,
    item_sources,
    item_audio_source,
    travelator_source_id,
)

if TYPE_CHECKING:
    from .server import SignalingServer

# A travelling listener only opens sources it will hear for at least this long.
MIN_ROUTE_DWELL_MS = 1000
ROUTE_SAMPLE_SQUARES = 0.5
MAX_ROUTE_SAMPLES = 256


def path_bounds(first: AcousticPoint, second: AcousticPoint) -> Bounds:
    """Conservatively index each acoustic segment for selective geometry invalidation."""
    return Bounds(
        min(first.x, second.x),
        min(first.y, second.y),
        min(first.z, second.z),
        max(first.x, second.x),
        max(first.y, second.y),
        max(first.z, second.z),
    )


def wall_bounds(wall: WallStructure) -> Bounds:
    """Include the half-cell wall plane and its full vertical acoustic extent."""
    x, y = wall.startX, wall.startY
    return Bounds(
        x - 0.5,
        y - 0.5,
        wall.floorZ,
        x + (wall.length if wall.orientation == "horizontal" else 0.5),
        y + (wall.length if wall.orientation == "vertical" else 0.5),
        wall.floorZ + wall.height,
    )


@dataclass(frozen=True)
class _Entry:
    source: AcousticPoint
    plan: AcousticPlan
    sampled_at: int
    listener: AcousticPoint
    source_environment_id: str | None
    listener_environment_id: str | None

    def semantic(self) -> tuple:
        # Elapsed phase time changes on the device, not in incremental equality.
        return (
            self.source,
            self.source_environment_id,
            self.listener_environment_id,
            self.plan.walls,
            tuple(
                (
                    barrier.zone_id,
                    barrier.sound_transmission,
                    barrier.occlusion_lowpass_hz,
                    barrier.strength if barrier.phase is None else None,
                    (barrier.phase.id, barrier.phase.state, barrier.phase.durationMs)
                    if barrier.phase
                    else None,
                )
                for barrier in self.plan.barriers
            ),
        )


@dataclass
class _Route:
    """Presentation points of one in-flight teleport; never an authoritative position."""

    destination: AcousticPoint
    samples: tuple[AcousticPoint, ...] = ()
    sample_ms: float = 0.0
    _admissions: dict[
        str,
        tuple[WorldAudioSource, tuple[AcousticPoint, AcousticPoint, bool] | None],
    ] = field(default_factory=dict)

    def admission(
        self, source: WorldAudioSource
    ) -> tuple[AcousticPoint, AcousticPoint, bool] | None:
        """Return the listener and source points the trip hears a source from, if any.

        The flag says whether the trip hears it long enough to open it in advance:
        always at the destination, and along a route for ``MIN_ROUTE_DWELL_MS``.
        A brief crossing still gets a plan, so a source already playing stays audible.
        """
        cached = self._admissions.get(source.id)
        if cached is not None and cached[0] is source:
            return cached[1]
        result: tuple[AcousticPoint, AcousticPoint, bool] | None
        position = source.admission_point(self.destination)
        if position is not None:
            result = (self.destination, position, True)
        else:
            admitted = [
                (point, position)
                for point in self.samples
                if (position := source.admission_point(point)) is not None
            ]
            nearest = min(
                admitted,
                key=lambda pair: dist(
                    (pair[0].x, pair[0].y, pair[0].z),
                    (pair[1].x, pair[1].y, pair[1].z),
                ),
                default=None,
            )
            result = (
                None
                if nearest is None
                else (
                    *nearest,
                    len(admitted) * self.sample_ms >= MIN_ROUTE_DWELL_MS,
                )
            )
        self._admissions[source.id] = (source, result)
        return result


@dataclass
class _PrivateSources:
    """Active playback anchors and their audible footprints for one recipient."""

    sources: dict[str, WorldAudioSource] = field(default_factory=dict)
    volumes: SpatialVolumes[str] = field(default_factory=SpatialVolumes)


class WorldAcoustics:
    """Index sources, listeners and subscribed paths; serialize only changed entries."""

    COMMIT_EVENTS = ENVIRONMENT_EVENTS + (
        WelcomePacket,
        WorldRestoredPacket,
        BroadcastPositionPacket,
        BroadcastTeleportCompletePacket,
        ItemUpsertPacket,
        ItemRemovePacket,
        AmbianceUpsertPacket,
        AmbianceRemovePacket,
        ElevatorPositionPacket,
        ElevatorUpsertPacket,
        ElevatorRemovePacket,
        StructureUpsertPacket,
        StructureRemovePacket,
        UserLeftPacket,
    )
    EVENTS = COMMIT_EVENTS + (ElevatorStatusPacket,)

    def __init__(self, server: SignalingServer) -> None:
        """Bind the world without taking ownership of its data or transport."""
        self.server = server
        self.catalog = WorldAudioCatalog()
        self.environments = EnvironmentIndex()
        self.listeners: dict[str, ClientConnection] = {}
        self.listener_index: SpatialVolumes[str] = SpatialVolumes()
        self.entries: dict[str, dict[str, _Entry]] = {}
        self.private_sources: dict[str, _PrivateSources] = {}
        self.routes: dict[str, _Route] = {}
        self.subscribers: dict[str, set[str]] = {}
        self.paths: SpatialVolumes[tuple[str, str]] = SpatialVolumes()
        self.dirty: dict[str, dict[str, bool]] = {}
        self.walls: dict[str, WallStructure] = {}
        self._loaded = False
        self.zone_paths: dict[str, set[tuple[str, str]]] = {}
        self.entry_zones: dict[tuple[str, str], tuple[str, ...]] = {}
        self._committed: dict[int, ReferenceType[object]] = {}
        self._evaluators: dict[tuple[str, str], tuple[AcousticEvaluator, int]] = {}
        self._enclosure_changes: set[str] = set()
        self.plan_count = 0
        self.serialized_count = 0
        self.environment_bounds: tuple[Bounds, ...] = ()
        self._environment_ids: dict[AcousticPoint, str | None] = {}
        self._listener_contexts: dict[str, AudioListenerContext] = {}

    def _index_listener(self, listener: ClientConnection) -> None:
        self.listeners[listener.id] = listener
        position = self.server.incline_service.spatial_position(listener)
        self.listener_index.upsert(
            listener.id,
            Bounds(*position, *position),
        )

    def _load(self) -> None:
        # A restored world replaces the sources any in-flight preparation named.
        self.routes.clear()
        self.catalog = WorldAudioCatalog()
        self.entries.clear()
        self.private_sources.clear()
        self.subscribers.clear()
        self.paths.clear()
        self.dirty.clear()
        self.zone_paths.clear()
        self.entry_zones.clear()
        self.listeners.clear()
        self.listener_index.clear()
        for listener in self.server.clients.values():
            self._index_listener(listener)
        for item in self.server.items.values():
            sources = self._item_sources(item)
            self.catalog.replace(f"item:{item.id}", sources)
        for region in self.server.ambiance_service.ambiances.values():
            self.catalog.replace(f"ambiance:{region.id}", (ambiance_source(region),))
        for elevator_id in self.server.elevator_service.elevators:
            self.catalog.replace(
                f"elevator:{elevator_id}", self._elevator_sources(elevator_id)
            )
        for listener in self.server.clients.values():
            self.catalog.replace(f"peer:{listener.id}", self._peer_sources(listener))
        self.environments = EnvironmentIndex()
        for platform in self.server.platform_service.platforms.values():
            self.environments.upsert(platform_environment(platform))
        for named_region in self.server.region_service.regions.values():
            self.environments.upsert(region_environment(named_region))
        self._environment_ids.clear()
        self._listener_contexts.clear()
        self.walls = {
            identity: wall.model_copy(deep=True)
            for identity, wall in self.server.structure_service.structures.items()
        }
        self._loaded = True

    @staticmethod
    def _active_listener(client: ClientConnection) -> bool:
        return (
            client.authenticated
            and client.world_ready
            and not client.revoked
            and not client.session_replaced
        )

    def item_source(self, item: WorldItem) -> WorldAudioSource:
        """Resolve a producer against the same canonical placement as world rendering."""
        if not self._loaded:
            self._load()
        return self._place_carried_source(item_audio_source(item))

    def _place_carried_source(self, source: WorldAudioSource) -> WorldAudioSource:
        carrier = self.listeners.get(source.carrier_id) if source.carrier_id else None
        if carrier is None:
            return source
        point = acoustic_point(carrier, self.server.incline_service)
        return replace(
            source,
            bounds=Bounds(point.x, point.y, point.z, point.x, point.y, point.z),
            zone_id=point.acoustic_zone_id,
        )

    def item_source_point(self, item: WorldItem) -> AcousticPoint:
        """Return a canonical event origin; recipient transforms resolve broad footprints."""
        return self.item_source(item).point(
            AcousticPoint(item.x, item.y, item.z, f"floor:{item.z}")
        )

    def item_in_range(self, client: ClientConnection, item: WorldItem) -> bool:
        """Do not discard an existing timeline because its current gain is zero."""
        return (
            self._active_listener(client)
            and self.item_source(item).admission_point(
                acoustic_point(client, self.server.incline_service)
            )
            is not None
        )

    def item_listeners(self, item: WorldItem) -> list[ClientConnection]:
        """Return the active listeners an item's use sound would reach."""
        source = self.item_source(item)
        return [
            listener
            for listener in self.listener_candidates(
                expanded(source.bounds, source.radius)
            )
            if self._active_listener(listener)
            and source.admission_point(
                acoustic_point(listener, self.server.incline_service)
            )
            is not None
        ]

    def item_has_listener(self, item: WorldItem) -> bool:
        """Use local listener buckets before allocating producer playback/metadata work."""
        source = self.item_source(item)
        return any(
            self._active_listener(self.listeners[identity])
            and source.admission_point(
                acoustic_point(self.listeners[identity], self.server.incline_service)
            )
            is not None
            for identity in self.listener_index.intersecting(
                expanded(source.bounds, source.radius)
            )
        )

    def listener_candidates(self, bounds: Bounds) -> list[ClientConnection]:
        """Select nearby indexed connections before scheduling recipient writes."""
        self._ensure_loaded()
        return [
            self.listeners[identity]
            for identity in self.listener_index.intersecting(bounds)
        ]

    def register_listener(self, listener: ClientConnection) -> None:
        """Enroll a connection's position and any source it already owns."""
        self._ensure_loaded()
        self._index_listener(listener)
        self._replace(f"peer:{listener.id}", self._peer_sources(listener))

    def _item_sources(self, item: WorldItem) -> tuple[WorldAudioSource, ...]:
        return tuple(
            self._place_carried_source(source) for source in item_sources(item)
        )

    def _elevator_sources(self, elevator_id: str) -> tuple[WorldAudioSource, ...]:
        elevator = self.server.elevator_service.elevators.get(elevator_id)
        if elevator is None:
            return ()
        runtime = self.server.elevator_runtime
        return elevator_sources(
            elevator, runtime.live(elevator_id), runtime.car_position(elevator)
        )

    def _peer_sources(self, peer: ClientConnection) -> tuple[WorldAudioSource, ...]:
        if not peer.riding_travelator_id:
            return ()
        point = acoustic_point(peer, self.server.incline_service)
        return (
            WorldAudioSource(
                travelator_source_id(peer.id),
                peer.id,
                Bounds(point.x, point.y, point.z, point.x, point.y, point.z),
                self.server.hearing_radius,
                zone_id=point.acoustic_zone_id,
            ),
        )

    def _mark_dirty(self, listener: str, identity: str, geometry: bool = True) -> None:
        pending = self.dirty.setdefault(listener, {})
        pending[identity] = geometry or pending.get(identity, False)

    def _invalidate_zone(self, zone: str) -> None:
        for listener, identity in self.zone_paths.get(zone, ()):
            self._mark_dirty(listener, identity)

    def _mark_sources(
        self, identities: set[str], old: dict[str, WorldAudioSource]
    ) -> None:
        for identity in identities:
            recipients = set(self.subscribers.get(identity, ()))
            for source in (old.get(identity), self.catalog.sources.get(identity)):
                if source is not None:
                    recipients.update(
                        self.listener_index.intersecting(
                            expanded(source.bounds, source.radius)
                        )
                    )
            for recipient in recipients:
                self._mark_dirty(recipient, identity)

    def _replace(self, owner: str, sources: tuple[WorldAudioSource, ...]) -> None:
        old = {
            identity: self.catalog.sources[identity]
            for identity in self.catalog.owners.get(owner, ())
        }
        identities = self.catalog.replace(owner, sources)
        self._mark_sources(identities, old)

    def _replace_enclosing(
        self, owner: str, sources: tuple[WorldAudioSource, ...]
    ) -> None:
        zones = self.catalog.enclosure_zones(owner)
        self._replace(owner, sources)
        zones.update(self.catalog.enclosure_zones(owner))
        self._enclosure_changes.update(zones)
        for zone in zones:
            self._invalidate_zone(zone)

    def _invalidate_bounds(self, bounds: Bounds, *, geometry: bool = True) -> None:
        for listener, identity in self.paths.intersecting(bounds):
            self._mark_dirty(listener, identity, geometry)

    def _mark_listener_sources(self, listener: ClientConnection) -> None:
        # Keep the old subscriptions in scope so movement can withdraw their plans.
        position = self.server.incline_service.spatial_position(listener)
        identities = set(self.entries.get(listener.id, ()))
        identities.update(self.catalog.volumes.at(*position))
        private = self.private_sources.get(listener.id)
        if private is not None:
            identities.update(private.volumes.at(*position))
        pending = self.dirty.setdefault(listener.id, {})
        pending.update(dict.fromkeys(identities, True))

    def _ensure_loaded(self) -> None:
        if not self._loaded:
            self._load()

    def commit(self, event: object) -> bool:
        """Update shared acoustic state before any recipient can await its write."""
        if not isinstance(event, self.COMMIT_EVENTS):
            return False
        identity = id(event)
        if identity in self._committed:
            return False

        def forget(reference: ReferenceType[object]) -> None:
            if self._committed.get(identity) is reference:
                self._committed.pop(identity)

        self._committed[identity] = ref(event, forget)
        self._evaluators.clear()
        self._enclosure_changes.clear()
        self._environment_ids.clear()
        self.environment_bounds = ()
        if isinstance(event, WorldRestoredPacket):
            self._load()
        else:
            self._ensure_loaded()
        self._apply_commit(event)
        return True

    def _apply_commit(self, event: object) -> None:
        if isinstance(
            event, (BroadcastPositionPacket, BroadcastTeleportCompletePacket)
        ):
            # The authoritative arrival or cancellation supersedes any preparation.
            self.routes.pop(event.id, None)
            listener = self.listeners.get(event.id)
            if listener is not None:
                self._index_listener(listener)
                self._replace(f"peer:{listener.id}", self._peer_sources(listener))
                owners = {
                    self.catalog.sources[identity].owner_id
                    for identity in self.catalog.carriers.get(listener.id, ())
                }
                for owner in owners:
                    item = self.server.items.get(owner)
                    if item is not None:
                        self._replace(f"item:{owner}", self._item_sources(item))
                self._mark_listener_sources(listener)
        elif isinstance(event, (ItemUpsertPacket, ItemRemovePacket)):
            item_id = (
                event.item.id if isinstance(event, ItemUpsertPacket) else event.itemId
            )
            item = self.server.items.get(item_id)
            self._replace_enclosing(
                f"item:{item_id}", self._item_sources(item) if item else ()
            )
        elif isinstance(event, ElevatorPositionPacket):
            self._replace(
                f"elevator:{event.elevatorId}",
                self._elevator_sources(event.elevatorId),
            )
        elif isinstance(event, (ElevatorUpsertPacket, ElevatorRemovePacket)):
            identity = (
                event.elevator.id
                if isinstance(event, ElevatorUpsertPacket)
                else event.elevatorId
            )
            self._replace_enclosing(
                f"elevator:{identity}", self._elevator_sources(identity)
            )
        elif isinstance(event, (AmbianceUpsertPacket, AmbianceRemovePacket)):
            identity = (
                event.ambiance.id
                if isinstance(event, AmbianceUpsertPacket)
                else event.ambianceId
            )
            ambiance = self.server.ambiance_service.ambiances.get(identity)
            self._replace(
                f"ambiance:{identity}",
                (ambiance_source(ambiance),) if ambiance is not None else (),
            )
        elif isinstance(event, ENVIRONMENT_EVENTS):
            identity, volume = environment_event(
                event,
                self.server.platform_service.platforms,
                self.server.region_service.regions,
            )
            previous_volume = self.environments.volumes.get(identity)
            if previous_volume == volume:
                return
            if volume is not None:
                self.environments.upsert(volume)
            else:
                self.environments.remove(identity)
            self.environment_bounds = tuple(
                {
                    candidate.bounds
                    for candidate in (previous_volume, volume)
                    if candidate is not None and candidate.effects
                }
            )
            for changed in self.environment_bounds:
                self._invalidate_bounds(changed, geometry=False)
                for listener_id in self.listener_index.intersecting(changed):
                    self.dirty.setdefault(listener_id, {})
        elif isinstance(event, (StructureUpsertPacket, StructureRemovePacket)):
            identity = (
                event.structure.id
                if isinstance(event, StructureUpsertPacket)
                else event.structureId
            )
            previous = self.walls.get(identity)
            current = self.server.structure_service.structures.get(identity)
            if previous == current:
                return
            if previous is not None:
                self._invalidate_bounds(wall_bounds(previous))
            if current is None:
                self.walls.pop(identity, None)
            else:
                self.walls[identity] = current.model_copy(deep=True)
                self._invalidate_bounds(wall_bounds(current))
        elif isinstance(event, UserLeftPacket):
            self._replace(f"peer:{event.id}", ())
            self.drop_listener(event.id)

    def _remove_entry(self, listener: str, identity: str) -> None:
        self.entries.get(listener, {}).pop(identity, None)
        recipients = self.subscribers.get(identity)
        if recipients is not None:
            recipients.discard(listener)
            if not recipients:
                del self.subscribers[identity]
        self.paths.remove((listener, identity))
        key = (listener, identity)
        for zone in self.entry_zones.pop(key, ()):
            members = self.zone_paths[zone]
            members.discard(key)
            if not members:
                del self.zone_paths[zone]

    def begin_private(
        self, listener: ClientConnection, source: WorldAudioSource
    ) -> None:
        """Index an active lease for the recipient that owns it."""
        private = self.private_sources.get(listener.id)
        if private is None:
            private = _PrivateSources()
            self.private_sources[listener.id] = private
        private.volumes.upsert(source.id, expanded(source.bounds, source.radius))
        private.sources[source.id] = source
        self._mark_dirty(listener.id, source.id)

    def release_private(
        self, listener: ClientConnection, identity: str
    ) -> WorldAcousticsPacket:
        """End exactly one playback without evicting overlapping active sounds."""
        private = self.private_sources.get(listener.id)
        if private is not None:
            private.volumes.remove(identity)
            private.sources.pop(identity, None)
            if not private.sources:
                del self.private_sources[listener.id]
        self._remove_entry(listener.id, identity)
        self.dirty.get(listener.id, {}).pop(identity, None)
        return WorldAcousticsPacket(
            upserts=[],
            removedIds=[identity],
            listenerContext=self._listener_context(
                listener, acoustic_point(listener, self.server.incline_service)
            ),
        )

    def drop_listener(self, identity: str) -> None:
        """Release the last connection too, when no recipient can receive user-left."""
        for source in tuple(self.entries.get(identity, ())):
            self._remove_entry(identity, source)
        self.entries.pop(identity, None)
        self.private_sources.pop(identity, None)
        self.routes.pop(identity, None)
        self.dirty.pop(identity, None)
        self.listeners.pop(identity, None)
        self.listener_index.remove(identity)
        self._listener_contexts.pop(identity, None)

    def project(
        self,
        listener: ClientConnection,
        event: object,
        *,
        delivered_plan: WorldAcousticSource | None = None,
    ) -> WorldAcousticsPacket | None:
        """Publish affected plans while retaining blocked subscriptions.

        A delivered inline plan already supplies an unchanged private upsert.
        """
        if not self._active_listener(listener):
            return None
        self._ensure_loaded()
        reset = listener.id not in self.entries or isinstance(
            event, (WelcomePacket, WorldRestoredPacket)
        )
        if listener.id not in self.listeners:
            self.register_listener(listener)
        if reset:
            self._mark_listener_sources(listener)
        if not reset and listener.id not in self.dirty:
            return None
        entries = self.entries.setdefault(listener.id, {})
        identities = self.dirty.pop(listener.id, {})
        private = self.private_sources.get(listener.id)
        private_sources = private.sources if private is not None else {}
        upserts = []
        removed = []
        point = acoustic_point(listener, self.server.incline_service)
        context = self._listener_context(listener, point)
        context_changed = self._listener_contexts.get(listener.id) != context
        self._listener_contexts[listener.id] = context
        for identity in sorted(identities):
            source = private_sources.get(identity) or self.catalog.sources.get(identity)
            position = source.admission_point(point) if source else None
            listener_point = point
            route = self.routes.get(listener.id)
            if position is None and source is not None and route is not None:
                prepared = route.admission(source)
                if prepared is not None:
                    listener_point, position, _lasting = prepared
            if position is None:
                if identity in entries:
                    self._remove_entry(listener.id, identity)
                    removed.append(identity)
                continue
            previous = entries.get(identity)
            entry = self._resolve_entry(
                listener_point,
                position,
                previous if not identities[identity] else None,
            )
            self._remove_entry(listener.id, identity)
            entries[identity] = entry
            self.subscribers.setdefault(identity, set()).add(listener.id)
            self.paths.upsert(
                (listener.id, identity), path_bounds(listener_point, position)
            )
            zones = tuple(
                sorted(
                    {
                        zone
                        for zone in (
                            listener_point.acoustic_zone_id,
                            position.acoustic_zone_id,
                        )
                        if not zone.startswith("floor:")
                    }
                )
            )
            self.entry_zones[(listener.id, identity)] = zones
            for zone in zones:
                self.zone_paths.setdefault(zone, set()).add((listener.id, identity))
            if not reset and previous and previous.semantic() == entry.semantic():
                continue
            update = self._serialize(identity, entry)
            if (
                not reset
                and delivered_plan is not None
                and identity == delivered_plan.id
                and update == delivered_plan
                # A phase sample establishes a fresh receipt clock even if values match.
                and not any(barrier.phase is not None for barrier in update.barriers)
            ):
                continue
            upserts.append(update)
        if not reset and not upserts and not removed and not context_changed:
            return None
        return WorldAcousticsPacket(
            reset=reset,
            upserts=upserts,
            removedIds=removed,
            listenerContext=context,
        )

    def _listener_context(
        self, listener: ClientConnection, point: AcousticPoint
    ) -> AudioListenerContext:
        position = None
        if (point.x, point.y, point.z) != (listener.x, listener.y, listener.z):
            position = AudioListenerPosition(x=point.x, y=point.y, z=point.z)
        return AudioListenerContext(
            environmentId=self._environment_id(point), position=position
        )

    def prepare_route(
        self,
        listener: ClientConnection,
        origin: tuple[int, int, int],
        destination: tuple[int, int, int],
        duration_ms: int,
        travel: bool,
    ) -> WorldAcousticsPacket:
        """Plan the sources a teleport will hear and name those to open in advance.

        Every source heard at the destination or along a travel route gets a plan.
        ``preparedIds`` lists the ones the browser should open now: destination
        sources, and route sources the trip stays near long enough to hear. The
        listener's canonical position and admission are unchanged. Its next
        position commit, at arrival or cancellation, withdraws what it no longer hears.
        """
        self._ensure_loaded()
        end = AcousticPoint(*destination, floor_acoustic_zone_id(destination[2]))
        if not travel:
            self.routes[listener.id] = _Route(end)
            candidates = self.catalog.volumes.at(*destination)
        else:
            count = min(
                MAX_ROUTE_SAMPLES,
                ceil(dist(origin, destination) / ROUTE_SAMPLE_SQUARES) + 1,
            )
            samples = []
            for index in range(count):
                share = index / max(1, count - 1)
                x, y, z = (
                    start + (stop - start) * share
                    for start, stop in zip(origin, destination)
                )
                samples.append(AcousticPoint(x, y, z, floor_acoustic_zone_id(round(z))))
            self.routes[listener.id] = _Route(
                end, tuple(samples), max(0, duration_ms) / count
            )
            candidates = self.catalog.volumes.intersecting(path_bounds(samples[0], end))
        self.dirty.setdefault(listener.id, {}).update(dict.fromkeys(candidates, True))
        route = self.routes[listener.id]
        point = acoustic_point(listener, self.server.incline_service)
        prepared = sorted(
            identity
            for identity in candidates
            if (source := self.catalog.sources.get(identity)) is not None
            and source.admission_point(point) is None
            and (admission := route.admission(source)) is not None
            and admission[2]
        )
        packet = self.project(listener, None) or WorldAcousticsPacket(
            upserts=[], removedIds=[]
        )
        packet.preparedIds = prepared
        return packet

    def environment_id(self, point: AcousticPoint) -> str | None:
        """Share indexed selections across world, microphone and local-feedback adapters."""
        self._ensure_loaded()
        return self._environment_id(point)

    def _environment_id(self, point: AcousticPoint) -> str | None:
        if point not in self._environment_ids:
            self._environment_ids[point] = self.environments.at(point)
        return self._environment_ids[point]

    def changed_environment_bounds(self) -> tuple[Bounds, ...]:
        """Offer affected volumes to other indexed projections without a world scan."""
        return self.environment_bounds

    def changed_enclosure_zones(self) -> frozenset[str]:
        """Share the old and new enclosure zones touched by one committed event."""
        return frozenset(self._enclosure_changes)

    def sample_enclosures(
        self, zones: Iterable[str] | None = None
    ) -> tuple[int, dict[str, EnclosurePlan]]:
        """Sample indexed enclosures and attach the clock used for their phases."""
        self._ensure_loaded()
        sampled_at = self.server.item_service.now_ms()
        indexed = self.catalog.enclosures
        selected = indexed if zones is None else zones
        plans = {}
        for zone in selected:
            source = indexed.get(zone)
            if source is None or source.enclosure is None:
                continue
            item = self.server.items.get(source.owner_id)
            phase = (
                self.server.item_runtime.acoustic_phase(item)
                if item is not None
                else self.server.elevator_runtime.acoustic_phase(source.owner_id)
            )
            plans[zone] = source.enclosure.sample(zone, phase)
        return sampled_at, plans

    def _resolve_entry(
        self,
        point: AcousticPoint,
        position: AcousticPoint,
        previous: _Entry | None = None,
    ) -> _Entry:
        if previous and previous.source == position and previous.listener == point:
            return _Entry(
                position,
                previous.plan,
                previous.sampled_at,
                point,
                self._environment_id(position),
                self._environment_id(point),
            )
        zones_key = (
            min(point.acoustic_zone_id, position.acoustic_zone_id),
            max(point.acoustic_zone_id, position.acoustic_zone_id),
        )
        cached = self._evaluators.get(zones_key)
        if cached is None:
            sampled_at, enclosures = self.sample_enclosures(set(zones_key))
            cached = (
                AcousticEvaluator(self.server.structure_service, enclosures),
                sampled_at,
            )
            self._evaluators[zones_key] = cached
        evaluator, sampled_at = cached
        plan = evaluator.plan(point, position)
        self.plan_count += 1
        return _Entry(
            position,
            plan,
            sampled_at,
            point,
            self._environment_id(position),
            self._environment_id(point),
        )

    def _serialize(self, identity: str, entry: _Entry) -> WorldAcousticSource:
        self.serialized_count += 1
        position, plan = entry.source, entry.plan
        return WorldAcousticSource(
            id=identity,
            sourceEnvironmentId=entry.source_environment_id,
            listenerEnvironmentId=entry.listener_environment_id,
            x=position.x,
            y=position.y,
            z=position.z,
            acousticZoneId=position.acoustic_zone_id,
            gain=plan.walls.gain,
            lowpassHz=plan.walls.lowpass_hz,
            barriers=[
                VoiceAcousticBarrier(
                    soundTransmission=barrier.sound_transmission,
                    occlusionLowpassHz=barrier.occlusion_lowpass_hz,
                    strength=barrier.strength,
                    phase=barrier.phase.model_copy(
                        update={
                            "elapsedMs": barrier.phase.elapsedMs
                            + max(
                                0, self.server.item_service.now_ms() - entry.sampled_at
                            )
                        }
                    )
                    if barrier.phase
                    else None,
                )
                for barrier in plan.barriers
            ],
        )

    def initial_plan(
        self, listener: AcousticPoint, identity: str, source: AcousticPoint
    ) -> WorldAcousticSource:
        """Serialize the admitted point before the browser begins decoding."""
        self._ensure_loaded()
        return self._serialize(identity, self._resolve_entry(listener, source))
