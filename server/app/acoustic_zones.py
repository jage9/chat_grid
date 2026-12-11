"""Shared server-authoritative acoustic placement helpers."""

from __future__ import annotations

from typing import TYPE_CHECKING

from .acoustics import AcousticPoint
from .client import ClientConnection
from .protocol_models.player import BroadcastPositionPacket

if TYPE_CHECKING:
    from .incline_service import InclineService


def floor_acoustic_zone_id(z: int) -> str:
    """Return the stable acoustic-zone identifier for one world floor."""

    return f"floor:{z}"


def client_acoustic_zone_id(client: ClientConnection) -> str:
    """Return package-committed enclosure membership or the current floor."""
    return client.acoustic_enclosure_zone_id or floor_acoustic_zone_id(client.z)


def acoustic_point(client: ClientConnection, inclines: InclineService) -> AcousticPoint:
    """Pair the exact position with its committed floor or enclosure zone."""
    return AcousticPoint(
        *inclines.spatial_position(client), client_acoustic_zone_id(client)
    )


def client_position_packet(client: ClientConnection) -> BroadcastPositionPacket:
    """Build the canonical presence packet for a connected client."""

    return BroadcastPositionPacket(
        type="update_position",
        id=client.id,
        userId=client.user_id,
        x=client.x,
        y=client.y,
        z=client.z,
        facingDeg=client.facing_deg,
        acousticZoneId=client_acoustic_zone_id(client),
        ridingTravelatorId=client.riding_travelator_id,
    )
