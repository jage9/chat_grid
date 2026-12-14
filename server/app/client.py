"""Client connection model used by the signaling server."""

from __future__ import annotations

import asyncio
from dataclasses import dataclass, field
from typing import TYPE_CHECKING, Literal

if TYPE_CHECKING:
    from .playlist_editor import PlaylistDraft

from websockets.asyncio.server import ServerConnection

from .protocol_models.common import FacingDeg
from .protocol_models.items import ItemSessionKind

RateLimitName = Literal["chat", "piano", "item_changes", "item_updates", "speaking"]
# A session carries this placeholder until its first accepted nickname.
UNNAMED_NICKNAME = "user..."


@dataclass(frozen=True)
class ItemSession:
    """One server-issued item session owned by this connection."""

    id: str
    item_id: str
    kind: ItemSessionKind
    requires_proximity: bool = True
    accepts_interaction: bool = False
    action_id: str | None = None


@dataclass
class ItemManagementSession:
    """One operation and immutable source context bound to an item session."""

    session_id: str
    operation: str
    version: int
    quantity: int
    carrier_id: str | None
    stage: str
    target_user_id: str | None = None


@dataclass
class ClientConnection:
    """Represents one connected websocket client and its world state."""

    websocket: ServerConnection
    id: str
    admission_barrier: asyncio.Event | None = field(default=None, repr=False)
    delivery_lock: asyncio.Lock = field(default_factory=asyncio.Lock, repr=False)
    authenticated: bool = False
    revoked: bool = False
    session_replaced: bool = False
    user_id: str | None = None
    username: str | None = None
    role: str = "user"
    permissions: set[str] | None = None
    session_token: str | None = None
    media_token_expires_at: float = 0
    media_publish_allowed: bool | None = None
    item_management: ItemManagementSession | None = None
    playlist_draft: PlaylistDraft | None = None
    nickname: str = UNNAMED_NICKNAME
    saved_x: int | None = None
    saved_y: int | None = None
    saved_z: int | None = None
    saved_facing_deg: int | None = None
    x: int = 20
    y: int = 20
    z: int = 0
    facing_deg: FacingDeg = 0
    last_position_update_ms: int = 0
    last_seen_at_ms: int = 0
    next_movement_at_ms: int = 0
    last_movement_at_ms: int | None = None
    last_movement_interval_ms: int = 0
    projected_movement_policy: tuple[int, int, int] | None = None
    riding_travelator_id: str | None = None
    # Read only through InclineService.position, which rechecks coordinates.
    incline_id: str | None = None
    incline_progress: int | None = None
    # One-shot: the incline whose endpoint the last accepted step landed on.
    # The arrival projection consumes it to name the landing platform instead
    # of that incline's entrance.
    landed_from_incline_id: str | None = None
    climb_task: asyncio.Task[None] | None = field(default=None, repr=False)
    climb_repeat: Literal["up", "down"] | None = None
    motion_generation: int = 0
    blocked_travelator_contact: tuple[str, int, int] | None = None
    blocked_walk_contact: tuple[str, int, int] | None = None
    blocked_walk_at_ms: int = 0
    # Square, acoustic zone and incline (if on one) of the last arrival.
    discovery_position: tuple[int, int, int, str, str | None] | None = None
    discovery_climb_progress: int | None = None
    discovery_features: frozenset[str] = frozenset()
    # Consumed by arrival discovery after the accepted movement publishes its position.
    arrival_crossed_doors: frozenset[tuple[str, str]] = frozenset()
    # Track quota crossings without scanning the grid on every item audio/pose update.
    projected_owned_items: set[str] = field(default_factory=set)
    item_session: ItemSession | None = None
    # (item, rule) pairs that fired a once-per-visit rule this session.
    rule_visits: set[tuple[str, str]] = field(default_factory=set)
    # Item whose rule traces this session receives, if any.
    rule_watch: str | None = None
    # The rules editor's unsaved rule or variable draft, by item.
    rules_editor: dict | None = None
    # Fixed-window state per limit: (window index, actions used in that window).
    rate_limit_windows: dict[RateLimitName, tuple[int, int]] = field(
        default_factory=dict
    )
    world_ready: bool = False
    elevator_id: str | None = None
    acoustic_enclosure_zone_id: str | None = None
    trusted_proxy: bool = False

    def summary(self) -> dict[str, str | int]:
        """Return a compact serializable snapshot for logs/diagnostics."""

        return {
            "id": self.id,
            "nickname": self.nickname,
            "x": self.x,
            "y": self.y,
            "z": self.z,
            "facingDeg": self.facing_deg,
        }
