"""Transport-independent identities, placement and audible bounds for world audio."""

from __future__ import annotations

from dataclasses import dataclass
from math import dist, isfinite

from .acoustics import AcousticPoint
from .protocol_models.spaces import AmbianceRegion
from .protocol_models.items import WorldItem
from .spatial_volumes import Bounds, SpatialVolumes


def item_source_id(owner: str, role: str = "emit") -> str:
    """Keep identity stable across movement, playback restarts and renderer changes."""
    return f"item:{owner}:{role}"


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
    provides_acoustic_zone: bool = False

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
    floors = tuple(
        float(z)
        for z in item.params.get("floorZs", ())
        if isinstance(z, (int, float)) and isfinite(z)
    )
    bounds = Bounds(
        item.x,
        item.y,
        min(floors, default=item.z),
        item.endX if item.endX is not None else item.x,
        item.endY if item.endY is not None else item.y,
        max(floors, default=item.endZ if item.endZ is not None else item.z),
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

    def replace(self, owner: str, sources: tuple[WorldAudioSource, ...]) -> set[str]:
        """Replace only one owner's roles, returning old and new affected IDs."""
        affected = self.owners.pop(owner, set())
        for identity in affected:
            old = self.sources.pop(identity)
            self.volumes.remove(identity)
            if old.carrier_id:
                carried = self.carriers[old.carrier_id]
                carried.discard(identity)
                if not carried:
                    del self.carriers[old.carrier_id]
        identities = set()
        for source in sources:
            identities.add(source.id)
            self.sources[source.id] = source
            self.volumes.upsert(source.id, expanded(source.bounds, source.radius))
            if source.carrier_id:
                self.carriers.setdefault(source.carrier_id, set()).add(source.id)
        if identities:
            self.owners[owner] = identities
        return affected | identities
