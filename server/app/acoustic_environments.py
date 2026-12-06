"""Select authored acoustic environments consistently for server projections."""

from __future__ import annotations

from typing import TYPE_CHECKING

from .acoustics import AcousticPoint
from .models import Platform

if TYPE_CHECKING:
    from .server import SignalingServer


def environment_id(server: SignalingServer, point: AcousticPoint) -> str | None:
    """Choose highest-priority nonempty chain; stable identities break inclusive overlaps."""
    if point.acoustic_zone_id.startswith("elevator:"):
        return None
    candidates = []
    for prefix, spaces in (
        ("platform", server.platform_service.platforms.values()),
        ("region", server.region_service.regions.values()),
    ):
        for space in spaces:
            elevation = space.z if isinstance(space, Platform) else space.floorZ
            if (
                space.effects
                and point.z == elevation
                and space.startX <= point.x <= space.endX
                and space.startY <= point.y <= space.endY
            ):
                candidates.append((-space.environmentPriority, f"{prefix}:{space.id}"))
    return min(candidates)[1] if candidates else None
