"""Reusable indexed environmental effect volumes, independent of audio adapters."""

from __future__ import annotations

from collections.abc import Mapping
from dataclasses import dataclass

from .acoustics import AcousticPoint
from .protocol_models.audio import EffectStage
from .protocol_models.spaces import Platform, NamedRegion
from .protocol_models.builder import (
    PlatformUpsertPacket,
    PlatformRemovePacket,
    RegionUpsertPacket,
    RegionRemovePacket,
)
from .spatial_volumes import Bounds, SpatialVolumes

ENVIRONMENT_EVENTS = (
    PlatformUpsertPacket,
    PlatformRemovePacket,
    RegionUpsertPacket,
    RegionRemovePacket,
)


@dataclass(frozen=True)
class EnvironmentVolume:
    """An authored environment with optional zone scope and deterministic overlap policy."""

    id: str
    bounds: Bounds
    priority: int
    effects: tuple[EffectStage, ...]
    zone_id: str | None = None


class EnvironmentIndex:
    """Select local configured volumes; an empty default chain is no environment."""

    def __init__(self) -> None:
        """Start an empty index ready for platform, region or future zone providers."""
        self.volumes: dict[str, EnvironmentVolume] = {}
        self.spatial: SpatialVolumes[str] = SpatialVolumes()

    def upsert(self, volume: EnvironmentVolume) -> None:
        """Replace one authored volume, leaving unrelated spatial buckets untouched."""
        if not volume.effects:
            self.remove(volume.id)
            return
        self.volumes[volume.id] = volume
        self.spatial.upsert(volume.id, volume.bounds)

    def remove(self, identity: str) -> None:
        """Release one deleted or unconfigured volume."""
        self.volumes.pop(identity, None)
        self.spatial.remove(identity)

    def at(self, point: AcousticPoint) -> str | None:
        """Choose highest priority, then stable ID, among exact local matches."""
        candidates = (
            self.volumes[identity]
            for identity in self.spatial.at(point.x, point.y, point.z)
        )
        selected = min(
            (
                volume
                for volume in candidates
                if volume.zone_id is None or volume.zone_id == point.acoustic_zone_id
            ),
            key=lambda volume: (-volume.priority, volume.id),
            default=None,
        )
        return selected.id if selected else None


def platform_environment(platform: Platform) -> EnvironmentVolume:
    """Describe a floor rectangle without adding a platform rule to the selector."""
    return EnvironmentVolume(
        f"platform:{platform.id}",
        Bounds(
            platform.startX,
            platform.startY,
            platform.z,
            platform.endX,
            platform.endY,
            platform.z,
        ),
        platform.environmentPriority,
        tuple(platform.effects),
    )


def region_environment(region: NamedRegion) -> EnvironmentVolume:
    """Describe a named rectangle using the same generic volume contract."""
    return EnvironmentVolume(
        f"region:{region.id}",
        Bounds(
            region.startX,
            region.startY,
            region.floorZ,
            region.endX,
            region.endY,
            region.floorZ,
        ),
        region.environmentPriority,
        tuple(region.effects),
    )


def environment_event(
    event: object,
    platforms: Mapping[str, Platform],
    regions: Mapping[str, NamedRegion],
) -> tuple[str, EnvironmentVolume | None]:
    """Resolve a touched volume from its canonical owner, including after removal."""
    if isinstance(event, (PlatformUpsertPacket, PlatformRemovePacket)):
        identity = (
            event.platform.id
            if isinstance(event, PlatformUpsertPacket)
            else event.platformId
        )
        platform = platforms.get(identity)
        return f"platform:{identity}", platform_environment(
            platform
        ) if platform else None
    if isinstance(event, (RegionUpsertPacket, RegionRemovePacket)):
        identity = (
            event.region.id if isinstance(event, RegionUpsertPacket) else event.regionId
        )
        region = regions.get(identity)
        return f"region:{identity}", region_environment(region) if region else None
    raise TypeError("Expected a committed environment container event.")
