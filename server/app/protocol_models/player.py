"""Player packet and data contracts."""

from __future__ import annotations

from pydantic import BaseModel, Field, FiniteFloat, StrictInt
from ..names import CHAT_COMPOSE_MAX_LENGTH
from typing import Literal
from .audio import AudioPosition
from .common import BasePacket, FacingDeg, Position, TravelTimeMs
from .context_actions import ContextActionDescriptor


class MovePacket(BasePacket):
    """Request one walking step from the server's current position and heading."""

    type: Literal["move"]
    dx: StrictInt = Field(ge=-1, le=1)
    dy: StrictInt = Field(ge=-1, le=1)
    relativeToFacing: bool = Field(default=False, strict=True)


class ClimbPacket(BasePacket):
    """Request one step up or down the incline at, or leading from, the player's square."""

    type: Literal["climb"]
    direction: Literal["up", "down"]


class TurnPacket(BasePacket):
    """Request one relative 45-degree player turn."""

    type: Literal["turn"]
    direction: Literal["left", "right"]


class TeleportToPacket(BasePacket):
    """Request a server-resolved snapshot of a listed ground item."""

    type: Literal["teleport_to"]
    targetKind: Literal["item"]
    targetId: str = Field(min_length=1, max_length=128)
    requestId: str | None = Field(default=None, min_length=1, max_length=128)


class TeleportTargetResultPacket(BasePacket):
    """Report acceptance or an actionable target-validation error."""

    type: Literal["teleport_target_result"] = "teleport_target_result"
    ok: bool
    message: str = ""
    requestId: str | None = None


class UpdateNicknamePacket(BasePacket):
    type: Literal["update_nickname"]
    nickname: str = Field(max_length=CHAT_COMPOSE_MAX_LENGTH)


class LocatePacket(BasePacket):
    """Find the closest visible user or unheld item on the actor's elevation."""

    type: Literal["locate"]
    kind: Literal["user", "item"]


class LocatedTarget(BaseModel):
    """Keep the nearest cell for readouts and the exact step for positional audio."""

    id: str
    x: int
    y: int
    z: int
    description: str = ""
    position: AudioPosition | None = None


class WorldReadoutPacket(BasePacket):
    """Request a current canonical description or list when its UI is opened."""

    type: Literal["world_readout"]
    requestId: str = Field(min_length=1, max_length=128)
    kind: Literal["location", "users", "items", "people", "held", "landmarks"]


class WorldReadoutEntry(BaseModel):
    """One ordered identity with its canonical location and relative description."""

    id: str
    label: str
    x: int | FiniteFloat
    y: int | FiniteFloat
    z: int | FiniteFloat
    location: str
    direction: str
    carrying: str = ""
    presence: str = ""
    # For a landmark, its kind, such as platform or elevator.
    landmark: str = ""
    # Current server-offered actions for this landmark.
    actions: list[ContextActionDescriptor] = Field(default_factory=list)
    # A door's wall id; empty for every other landmark.
    parent: str = ""
    description: str


class WorldReadoutResultPacket(BasePacket):
    """Return an opening-time snapshot without repeated world-wide recomputation."""

    type: Literal["world_readout_result"] = "world_readout_result"
    requestId: str
    kind: Literal["location", "users", "items", "people", "held", "landmarks"]
    entries: list[WorldReadoutEntry] = Field(default_factory=list)
    text: str = ""
    hasStructures: bool = False


class ClimbRefusedPacket(BasePacket):
    """Tell the climbing player why no incline step goes the way they asked."""

    type: Literal["climb_refused"] = "climb_refused"
    message: str


class NavigationDirection(BaseModel):
    """World-relative unit direction for a navigation cue, or zero when here."""

    dx: int = 0
    dy: int = 0
    dz: int = 0


class LocationArrivalEntry(BaseModel):
    """One fresh discovery, optionally associated with a navigation cue."""

    label: str
    navigation: NavigationDirection | None = None


class LocationArrivalPacket(BasePacket):
    """Describe newly discovered features for the moving player only."""

    type: Literal["location_arrival"] = "location_arrival"
    x: int
    y: int
    z: int
    acousticZoneId: str
    entries: list[LocationArrivalEntry]
    hasItem: bool = False
    hasUser: bool = False


class LocateResultPacket(BasePacket):
    type: Literal["locate_result"] = "locate_result"
    kind: Literal["user", "item"]
    target: LocatedTarget | None


class PingPacket(BasePacket):
    type: Literal["ping"]
    clientSentAt: int


class MovementPolicyPacket(BasePacket):
    """Publish the grid's current walking and climbing cadence for one player."""

    type: Literal["movement_policy"] = "movement_policy"
    walkMs: TravelTimeMs
    climbUpMs: TravelTimeMs
    climbDownMs: TravelTimeMs


class BroadcastPositionPacket(BasePacket):
    """Publish authoritative placement and the account behind a voice session."""

    type: Literal["update_position"]
    id: str
    userId: str | None = None
    x: int
    y: int
    z: int
    facingDeg: FacingDeg
    acousticZoneId: str
    ridingTravelatorId: str | None = None
    travelatorId: str | None = None
    movement: Literal["walk", "travelator"] | None = None


class TeleportTransitionPacket(BasePacket):
    """Server-timed transition phase sent to the teleporting actor."""

    type: Literal["teleport_transition"]
    phase: Literal["start", "arrive", "complete", "cancel"]
    x: int
    y: int
    z: int
    durationMs: int = Field(gt=0)
    style: Literal["fade", "travel"] = "fade"
    message: str | None = None
    origin: Position | None = None


class BroadcastTeleportCompletePacket(BasePacket):
    type: Literal["teleport_complete"]
    id: str
    x: int
    y: int
    z: int
    facingDeg: FacingDeg
    acousticZoneId: str


class BroadcastNicknamePacket(BasePacket):
    type: Literal["update_nickname"]
    id: str
    nickname: str


class PongPacket(BasePacket):
    type: Literal["pong"]
    clientSentAt: int


class NicknameResultPacket(BasePacket):
    type: Literal["nickname_result"]
    accepted: bool
    requestedNickname: str
    effectiveNickname: str
    reason: str | None = None
