"""Transport-independent identities, placement and audible bounds for world audio."""

from __future__ import annotations

from dataclasses import dataclass
from math import dist, isfinite

from .acoustics import AcousticEnclosure, AcousticPoint
from .item_geometry import item_bounds, occupied_elevations
from .protocol_models.spaces import AmbianceRegion, Elevator, ElevatorLive
from .protocol_models.items import WorldItem
from .spatial_volumes import Bounds, SpatialVolumes


def item_source_id(owner: str, role: str = "emit") -> str:
    """Keep identity stable across movement, playback restarts and renderer changes."""
    return f"item:{owner}:{role}"


def elevator_source_id(owner: str, role: str) -> str:
    """Identify an elevator car's cabin enclosure or emitted sound."""
    return f"elevator:{owner}:{role}"


def ambiance_source_id(owner: str) -> str:
    """Identify one authored ambiance independently of the chosen sound resource."""
    return f"ambiance:{owner}"


def travelator_source_id(peer: str) -> str:
    """Keep a rider's loop anchor stable when changing belts or coordinates."""
    return f"peer:{peer}:travelator"


def sound_source_id(playback: str) -> str:
    """Address one issued playback instance independently of its coordinates or asset."""
    return f"sound:{playback}"


def expanded(bounds: Bounds, radius: float) -> Bounds:
    """Inflate a source footprint for the conservative audible candidate query."""
    return Bounds(
        bounds.min_x - radius,
        bounds.min_y - radius,
        bounds.min_z - radius,
        bounds.max_x + radius,
        bounds.max_y + radius,
        bounds.max_z + radius,
    )


@dataclass(frozen=True)
class WorldAudioSource:
    """One logical acoustic anchor; polyphony shares its plan, not its playhead."""

    id: str
    owner_id: str
    bounds: Bounds
    radius: float
    floors: tuple[float, ...] = ()
    zone_id: str | None = None
    carrier_id: str | None = None
    enclosure: AcousticEnclosure | None = None

    def __post_init__(self) -> None:
        """An enclosure requires an explicit zone distinct from the open floor."""
        if self.enclosure is not None and (
            not self.zone_id or self.zone_id.startswith("floor:")
        ):
            raise ValueError("An enclosure requires a non-floor acoustic zone ID.")

    def point(self, listener: AcousticPoint) -> AcousticPoint:
        """Match browser nearest-rectangle and stable nearest-served-floor rules."""
        z = (
            min(self.floors, key=lambda floor: abs(floor - listener.z))
            if self.floors
            else max(self.bounds.min_z, min(self.bounds.max_z, listener.z))
        )
        return AcousticPoint(
            max(self.bounds.min_x, min(self.bounds.max_x, listener.x)),
            max(self.bounds.min_y, min(self.bounds.max_y, listener.y)),
            z,
            self.zone_id or f"floor:{z:g}",
        )

    def admission_point(self, listener: AcousticPoint) -> AcousticPoint | None:
        """Admit by spherical range, independently of current wall/cabin transmission."""
        source = self.point(listener)
        return (
            source
            if dist(
                (listener.x, listener.y, listener.z), (source.x, source.y, source.z)
            )
            <= self.radius
            else None
        )


def item_source_bounds(item: WorldItem) -> tuple[Bounds, tuple[float, ...]]:
    """Share nearest-point placement between continuous and item-use events."""
    levels = occupied_elevations(item)
    floors = tuple(float(z) for z in levels) if levels is not None else ()
    start_x, start_y, start_z, end_x, end_y, end_z = item_bounds(item)
    bounds = Bounds(
        start_x,
        start_y,
        min(floors, default=start_z),
        end_x,
        end_y,
        max(floors, default=end_z),
    )
    return bounds, floors


def item_audio_source(item: WorldItem) -> WorldAudioSource:
    """Describe generic item placement/range even before playback resources are acquired."""
    from .item_catalog import get_item_global_properties

    bounds, floors = item_source_bounds(item)
    raw = item.params.get(
        "emitRange", get_item_global_properties(item.type)["emitRange"]
    )
    radius = (
        float(raw)
        if isinstance(raw, (int, float)) and isfinite(raw) and raw > 0
        else 15.0
    )
    return WorldAudioSource(
        item_source_id(item.id),
        item.id,
        bounds,
        radius,
        floors,
        carrier_id=item.carrierId,
    )


def item_sources(item: WorldItem) -> tuple[WorldAudioSource, ...]:
    """Describe configured generic emission plus package-owned additional roles."""
    from .items.registry import ITEM_AUDIO_SOURCE_PROVIDERS

    source = item_audio_source(item)
    result = []
    if item.params.get("emitSound", item.emitSound) or item.soundPlayback is not None:
        result.append(source)
    provider = ITEM_AUDIO_SOURCE_PROVIDERS.get(item.type)
    if provider is not None:
        result.extend(provider(item, source.radius))
    return tuple(result)


def elevator_sources(
    elevator: Elevator, live: ElevatorLive, car_z: int
) -> tuple[WorldAudioSource, ...]:
    """The car as an enclosure at its current height, plus its emitted sound.

    Both sit in the cabin's zone, so people outside hear them muffled while
    the door is shut, including as the car passes by.
    """
    from .elevator_runtime import elevator_acoustic_zone_id

    stop = elevator.landing
    bounds = Bounds(stop.x, stop.y, car_z, stop.x, stop.y, car_z)
    zone = elevator_acoustic_zone_id(elevator.id)
    state = live.state
    cabin = WorldAudioSource(
        elevator_source_id(elevator.id, "cabin"),
        elevator.id,
        bounds,
        float(elevator.emitRange),
        zone_id=zone,
        enclosure=AcousticEnclosure(
            sound_transmission=0.25,
            occlusion_lowpass_hz=800.0,
            is_open=state == "door_open",
            phase_state=state if state in ("opening", "arriving", "closing") else None,
        ),
    )
    if not elevator.emitSound:
        return (cabin,)
    emit = WorldAudioSource(
        elevator_source_id(elevator.id, "emit"),
        elevator.id,
        bounds,
        float(elevator.emitRange),
        zone_id=zone,
    )
    return (cabin, emit)


def ambiance_source(region: AmbianceRegion) -> WorldAudioSource:
    """Represent a rectangle as one listener-relative anchor with fade reach."""
    return WorldAudioSource(
        ambiance_source_id(region.id),
        region.id,
        Bounds(
            min(region.startX, region.endX),
            min(region.startY, region.endY),
            region.floorZ,
            max(region.startX, region.endX),
            max(region.startY, region.endY),
            region.floorZ,
        ),
        region.fadeDistance,
        zone_id=f"floor:{region.floorZ}",
    )


class WorldAudioCatalog:
    """Maintain source membership incrementally, with no per-listener world scans."""

    def __init__(self) -> None:
        """Start an empty catalogue ready for one world-load enumeration."""
        self.sources: dict[str, WorldAudioSource] = {}
        self.volumes: SpatialVolumes[str] = SpatialVolumes()
        self.owners: dict[str, set[str]] = {}
        self.carriers: dict[str, set[str]] = {}
        self.enclosures: dict[str, WorldAudioSource] = {}

    def enclosure_zones(self, owner: str) -> set[str]:
        """Find a single owner's enclosure zones through its existing anchor index."""
        return {
            source.zone_id
            for identity in self.owners.get(owner, ())
            if (source := self.sources[identity]).enclosure is not None
            and source.zone_id is not None
        }

    def replace(self, owner: str, sources: tuple[WorldAudioSource, ...]) -> set[str]:
        """Replace only one owner's roles, returning old and new affected IDs."""
        affected = self.owners.get(owner, set())
        identities = set()
        enclosures = {}
        for source in sources:
            if source.id in identities or (
                source.id in self.sources and source.id not in affected
            ):
                raise ValueError(f"An audio source already owns anchor {source.id}.")
            identities.add(source.id)
            zone = source.zone_id
            if source.enclosure is None or zone is None:
                continue
            existing = self.enclosures.get(zone)
            if zone in enclosures or (
                existing is not None and existing.id not in affected
            ):
                raise ValueError(f"An acoustic enclosure already owns zone {zone}.")
            enclosures[zone] = source
        self.owners.pop(owner, None)
        for identity in affected:
            old = self.sources.pop(identity)
            self.volumes.remove(identity)
            if old.enclosure is not None and old.zone_id is not None:
                del self.enclosures[old.zone_id]
            if old.carrier_id:
                carried = self.carriers[old.carrier_id]
                carried.discard(identity)
                if not carried:
                    del self.carriers[old.carrier_id]
        for source in sources:
            self.sources[source.id] = source
            self.volumes.upsert(source.id, expanded(source.bounds, source.radius))
            if source.carrier_id:
                self.carriers.setdefault(source.carrier_id, set()).add(source.id)
        if identities:
            self.owners[owner] = identities
        self.enclosures.update(enclosures)
        return affected | identities
