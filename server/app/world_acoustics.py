"""Incremental continuous world-audio plans, independent of microphone authorization."""

from __future__ import annotations

from collections.abc import Iterable
from dataclasses import dataclass, field, replace
from typing import TYPE_CHECKING

from .acoustics import AcousticEvaluator, AcousticPlan, AcousticPoint, EnclosurePlan
from .acoustic_environments import (
    EnvironmentIndex,
    ENVIRONMENT_EVENTS,
    platform_environment,
    region_environment,
    environment_event,
)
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
from .protocol_models.items import (
    ItemElevatorStatusPacket,
    ItemRemovePacket,
    ItemUpsertPacket,
    ElevatorPositionPacket,
    WorldItem,
)
from .protocol_models.session import UserLeftPacket, WelcomePacket, WorldRestoredPacket
from .protocol_models.audio import (
    VoiceAcousticBarrier,
    WorldAcousticSource,
    WorldAcousticsPacket,
    AudioListenerContext,
)
from .protocol_models.spaces import WallStructure
from .spatial_volumes import Bounds, SpatialVolumes
from .voice_acoustics import acoustic_point
from .world_audio_sources import (
    WorldAudioCatalog,
    WorldAudioSource,
    ambiance_source,
    expanded,
    item_sources,
    item_audio_source,
    travelator_source_id,
)

if TYPE_CHECKING:
    from .server import SignalingServer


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
class _PrivateSources:
    """Active playback anchors and their audible footprints for one recipient."""

    sources: dict[str, WorldAudioSource] = field(default_factory=dict)
    volumes: SpatialVolumes[str] = field(default_factory=SpatialVolumes)


class WorldAcoustics:
    """Index sources, listeners and subscribed paths; serialize only changed entries."""

    EVENTS = ENVIRONMENT_EVENTS + (
        WelcomePacket,
        WorldRestoredPacket,
        BroadcastPositionPacket,
        BroadcastTeleportCompletePacket,
        ItemUpsertPacket,
        ItemRemovePacket,
        ItemElevatorStatusPacket,
        AmbianceUpsertPacket,
        AmbianceRemovePacket,
        ElevatorPositionPacket,
        StructureUpsertPacket,
        StructureRemovePacket,
        UserLeftPacket,
    )

    def __init__(self, server: SignalingServer) -> None:
        """Bind the world without taking ownership of its data or transport."""
        self.server = server
        self.catalog = WorldAudioCatalog()
        self.environments = EnvironmentIndex()
        self.listeners: dict[str, ClientConnection] = {}
        self.listener_index: SpatialVolumes[str] = SpatialVolumes()
        self.entries: dict[str, dict[str, _Entry]] = {}
        self.private_sources: dict[str, _PrivateSources] = {}
        self.subscribers: dict[str, set[str]] = {}
        self.paths: SpatialVolumes[tuple[str, str]] = SpatialVolumes()
        self.dirty: dict[str, set[str]] = {}
        self.walls: dict[str, WallStructure] = {}
        self._loaded = False
        self.zone_paths: dict[str, set[tuple[str, str]]] = {}
        self.entry_zones: dict[tuple[str, str], tuple[str, ...]] = {}
        self._event: object | None = None
        self._evaluators: dict[tuple[str, str], tuple[AcousticEvaluator, int]] = {}
        self._enclosure_changes: set[str] = set()
        self.plan_count = 0
        self.serialized_count = 0
        self.environment_bounds: tuple[Bounds, ...] = ()
        self._environment_ids: dict[AcousticPoint, str | None] = {}
        self._listener_environments: dict[str, str | None] = {}
        self._environment_recipients: set[str] = set()

    def _index_listener(self, listener: ClientConnection) -> None:
        self.listeners[listener.id] = listener
        self.listener_index.upsert(
            listener.id,
            Bounds(
                listener.x, listener.y, listener.z, listener.x, listener.y, listener.z
            ),
        )

    def _load(self, projected_items: Iterable[WorldItem] = ()) -> None:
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
        projected_by_id = {item.id: item for item in projected_items}
        for item in self.server.items.values():
            sources = self._item_sources(projected_by_id.get(item.id, item))
            self.catalog.replace(f"item:{item.id}", sources)
        for region in self.server.ambiance_service.ambiances.values():
            self.catalog.replace(f"ambiance:{region.id}", (ambiance_source(region),))
        for listener in self.server.clients.values():
            self.catalog.replace(f"peer:{listener.id}", self._peer_sources(listener))
        self.environments = EnvironmentIndex()
        for platform in self.server.platform_service.platforms.values():
            self.environments.upsert(platform_environment(platform))
        for named_region in self.server.region_service.regions.values():
            self.environments.upsert(region_environment(named_region))
        self._environment_ids.clear()
        self._listener_environments.clear()
        self.walls = dict(self.server.structure_service.structures)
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
        point = acoustic_point(carrier)
        return replace(
            source,
            bounds=Bounds(point.x, point.y, point.z, point.x, point.y, point.z),
            floors=(),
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
            and self.item_source(item).admission_point(acoustic_point(client))
            is not None
        )

    def item_has_listener(self, item: WorldItem) -> bool:
        """Use local listener buckets before allocating producer playback/metadata work."""
        source = self.item_source(item)
        return any(
            self._active_listener(self.listeners[identity])
            and source.admission_point(acoustic_point(self.listeners[identity]))
            is not None
            for identity in self.listener_index.intersecting(
                expanded(source.bounds, source.radius)
            )
        )

    def _item_sources(self, item: WorldItem) -> tuple[WorldAudioSource, ...]:
        return tuple(
            self._place_carried_source(source) for source in item_sources(item)
        )

    def _peer_sources(self, peer: ClientConnection) -> tuple[WorldAudioSource, ...]:
        if not peer.riding_travelator_id:
            return ()
        point = acoustic_point(peer)
        return (
            WorldAudioSource(
                travelator_source_id(peer.id),
                peer.id,
                Bounds(point.x, point.y, point.z, point.x, point.y, point.z),
                self.server.hearing_radius,
                zone_id=point.acoustic_zone_id,
            ),
        )

    def _invalidate_zone(self, zone: str) -> None:
        for listener, identity in self.zone_paths.get(zone, ()):
            self.dirty.setdefault(listener, set()).add(identity)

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
                self.dirty.setdefault(recipient, set()).add(identity)

    def _replace(self, owner: str, sources: tuple[WorldAudioSource, ...]) -> None:
        old = {
            identity: self.catalog.sources[identity]
            for identity in self.catalog.owners.get(owner, ())
        }
        identities = self.catalog.replace(owner, sources)
        self._mark_sources(identities, old)

    def _replace_item(
        self, item_id: str, sources: tuple[WorldAudioSource, ...]
    ) -> None:
        owner = f"item:{item_id}"
        zones = self.catalog.enclosure_zones(owner)
        self._replace(owner, sources)
        zones.update(self.catalog.enclosure_zones(owner))
        self._enclosure_changes.update(zones)
        for zone in zones:
            self._invalidate_zone(zone)

    def _invalidate_bounds(self, bounds: Bounds) -> set[str]:
        recipients = set()
        for listener, identity in self.paths.intersecting(bounds):
            self.dirty.setdefault(listener, set()).add(identity)
            recipients.add(listener)
        return recipients

    def _mark_listener_sources(self, listener: ClientConnection) -> None:
        identities = self.dirty.setdefault(listener.id, set())
        # Keep the old subscriptions in scope so movement can withdraw their plans.
        identities.update(self.entries.get(listener.id, ()))
        position = listener.x, listener.y, listener.z
        identities.update(self.catalog.volumes.at(*position))
        private = self.private_sources.get(listener.id)
        if private is not None:
            identities.update(private.volumes.at(*position))

    def _prepare(self, event: object) -> None:
        if self._event is event:
            return
        self._event = event
        self._evaluators.clear()
        self._enclosure_changes.clear()
        self._environment_ids.clear()
        self.environment_bounds = ()
        self._environment_recipients.clear()
        if (
            not self._loaded
            or isinstance(event, WorldRestoredPacket)
            or (isinstance(event, WelcomePacket) and not self.listeners)
        ):
            projected = (
                event.items
                if isinstance(event, (WelcomePacket, WorldRestoredPacket))
                else None
            )
            self._load(WorldItem.model_validate(row) for row in projected or ())
        if isinstance(
            event, (BroadcastPositionPacket, BroadcastTeleportCompletePacket)
        ):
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
        elif isinstance(event, ItemUpsertPacket):
            self._replace_item(event.item.id, self._item_sources(event.item))
        elif isinstance(event, ItemRemovePacket):
            self._replace_item(event.itemId, ())
        elif isinstance(event, ElevatorPositionPacket):
            item = self.server.items.get(event.itemId)
            if item is not None:
                self._replace(
                    f"item:{item.id}",
                    self._item_sources(
                        item.model_copy(update={"elevatorTravelZ": event.z})
                    ),
                )
        elif isinstance(event, ItemElevatorStatusPacket):
            item = self.server.items.get(event.itemId)
            if item is not None:
                if event.event == "moving":
                    item = item.model_copy(update={"elevatorTravelZ": event.z})
                self._replace_item(item.id, self._item_sources(item))
        elif isinstance(event, AmbianceUpsertPacket):
            self._replace(
                f"ambiance:{event.ambiance.id}", (ambiance_source(event.ambiance),)
            )
        elif isinstance(event, AmbianceRemovePacket):
            self._replace(f"ambiance:{event.ambianceId}", ())
        elif isinstance(event, ENVIRONMENT_EVENTS):
            identity, volume = environment_event(event)
            previous_volume = self.environments.volumes.get(identity)
            bounds = []
            if previous_volume is not None:
                bounds.append(previous_volume.bounds)
            if volume is not None:
                self.environments.upsert(volume)
                if volume.effects:
                    bounds.append(volume.bounds)
            else:
                self.environments.remove(identity)
            self.environment_bounds = tuple(bounds)
            for changed in self.environment_bounds:
                self._environment_recipients.update(self._invalidate_bounds(changed))
                self._environment_recipients.update(
                    self.listener_index.intersecting(changed)
                )
            for listener_id in self._environment_recipients:
                self.dirty.setdefault(listener_id, set())
        elif isinstance(event, (StructureUpsertPacket, StructureRemovePacket)):
            identity = (
                event.structure.id
                if isinstance(event, StructureUpsertPacket)
                else event.structureId
            )
            previous = self.walls.pop(identity, None)
            if previous:
                self._invalidate_bounds(wall_bounds(previous))
            if isinstance(event, StructureUpsertPacket):
                self.walls[identity] = event.structure
                self._invalidate_bounds(wall_bounds(event.structure))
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
        self.dirty.setdefault(listener.id, set()).add(source.id)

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
        self.dirty.get(listener.id, set()).discard(identity)
        return WorldAcousticsPacket(
            upserts=[],
            removedIds=[identity],
            listenerContext=AudioListenerContext(
                environmentId=self._environment_id(acoustic_point(listener))
            ),
        )

    def drop_listener(self, identity: str) -> None:
        """Release the last connection too, when no recipient can receive user-left."""
        for source in tuple(self.entries.get(identity, ())):
            self._remove_entry(identity, source)
        self.entries.pop(identity, None)
        self.private_sources.pop(identity, None)
        self.dirty.pop(identity, None)
        self.listeners.pop(identity, None)
        self.listener_index.remove(identity)
        self._listener_environments.pop(identity, None)

    def project(
        self, listener: ClientConnection, event: object
    ) -> WorldAcousticsPacket | None:
        """Publish only affected plans; blocked sources remain subscribed for door changes."""
        if not self._active_listener(listener):
            return None
        self._prepare(event)
        reset = listener.id not in self.entries or isinstance(
            event, (WelcomePacket, WorldRestoredPacket)
        )
        if listener.id not in self.listeners:
            self._index_listener(listener)
            self._replace(f"peer:{listener.id}", self._peer_sources(listener))
        if isinstance(event, ItemElevatorStatusPacket):
            self._index_listener(listener)
        if reset or isinstance(event, ItemElevatorStatusPacket):
            self._mark_listener_sources(listener)
        if not reset and listener.id not in self.dirty:
            return None
        entries = self.entries.setdefault(listener.id, {})
        identities = self.dirty.pop(listener.id, set())
        private = self.private_sources.get(listener.id)
        private_sources = private.sources if private is not None else {}
        upserts = []
        removed = []
        point = acoustic_point(listener)
        listener_environment = self._environment_id(point)
        context_changed = (
            listener.id not in self._listener_environments
            or self._listener_environments[listener.id] != listener_environment
        )
        self._listener_environments[listener.id] = listener_environment
        for identity in sorted(identities):
            source = private_sources.get(identity) or self.catalog.sources.get(identity)
            position = source.admission_point(point) if source else None
            if position is None:
                if identity in entries:
                    self._remove_entry(listener.id, identity)
                    removed.append(identity)
                continue
            previous = entries.get(identity)
            entry = self._resolve_entry(
                point,
                position,
                previous if isinstance(event, ENVIRONMENT_EVENTS) else None,
            )
            self._remove_entry(listener.id, identity)
            entries[identity] = entry
            self.subscribers.setdefault(identity, set()).add(listener.id)
            self.paths.upsert((listener.id, identity), path_bounds(point, position))
            zones = tuple(
                sorted(
                    {
                        zone
                        for zone in (point.acoustic_zone_id, position.acoustic_zone_id)
                        if not zone.startswith("floor:")
                    }
                )
            )
            self.entry_zones[(listener.id, identity)] = zones
            for zone in zones:
                self.zone_paths.setdefault(zone, set()).add((listener.id, identity))
            if not reset and previous and previous.semantic() == entry.semantic():
                continue
            upserts.append(self._serialize(identity, entry))
        if not reset and not upserts and not removed and not context_changed:
            return None
        return WorldAcousticsPacket(
            reset=reset,
            upserts=upserts,
            removedIds=removed,
            listenerContext=AudioListenerContext(environmentId=listener_environment),
        )

    def environment_id(self, point: AcousticPoint, event: object) -> str | None:
        """Share indexed selections across world, microphone and local-feedback adapters."""
        self._prepare(event)
        return self._environment_id(point)

    def _environment_id(self, point: AcousticPoint) -> str | None:
        if point not in self._environment_ids:
            self._environment_ids[point] = self.environments.at(point)
        return self._environment_ids[point]

    def changed_environment_bounds(self, event: object) -> tuple[Bounds, ...]:
        """Offer affected volumes to other indexed projections without a world scan."""
        self._prepare(event)
        return self.environment_bounds

    def changed_enclosure_zones(self, event: object) -> frozenset[str]:
        """Share the old and new enclosure zones touched by one committed event."""
        self._prepare(event)
        return frozenset(self._enclosure_changes)

    def sample_enclosures(
        self, zones: Iterable[str] | None = None
    ) -> tuple[int, dict[str, EnclosurePlan]]:
        """Sample indexed enclosures and attach the clock used for their phases."""
        sampled_at = self.server.item_service.now_ms()
        indexed = self.catalog.enclosures
        selected = indexed if zones is None else zones
        plans = {}
        for zone in selected:
            source = indexed.get(zone)
            if source is None or source.enclosure is None:
                continue
            item = self.server.items.get(source.owner_id)
            phase = self.server.item_runtime.acoustic_phase(item) if item else None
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
        self, listener: ClientConnection, source: WorldAudioSource, event: object
    ) -> WorldAcousticSource:
        """Include the initial plan in the event, before the browser begins decoding."""
        self._prepare(event)
        point = acoustic_point(listener)
        return self._serialize(
            source.id, self._resolve_entry(point, source.point(point))
        )
