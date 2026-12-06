"""Pydantic packet and entity models shared across server message handling."""

from __future__ import annotations

from typing import Annotated, Literal, TypeAlias

from pydantic import (
    BaseModel,
    ConfigDict,
    Field,
    FiniteFloat,
    StrictInt,
    StringConstraints,
    field_validator,
    model_validator,
)
from .door_policy import PIN_MAX_LENGTH
from . import wire_metadata as metadata
from .wire_validation import entity_rows
from pydantic import ValidateAs, BeforeValidator
from .sound_library import SoundLibraryRequest

from .names import (
    CHAT_COMPOSE_MAX_LENGTH,
    CHAT_MESSAGE_MAX_LENGTH,
    ROLE_NAME_MAX_LENGTH,
)

ItemEditorValue: TypeAlias = Annotated[
    dict, ValidateAs(metadata.ItemEditorValue, lambda value: value)
]

WorldConfig: TypeAlias = Annotated[
    dict, ValidateAs(metadata.WorldConfig, lambda value: value)
]
ServerInfo: TypeAlias = Annotated[
    dict, ValidateAs(metadata.ServerInfo, lambda value: value)
]
SessionAuth: TypeAlias = Annotated[
    dict, ValidateAs(metadata.SessionAuth, lambda value: value)
]
UiDefinitions: TypeAlias = Annotated[
    dict, ValidateAs(metadata.UiDefinitions, lambda value: value)
]
EffectRow: TypeAlias = Annotated[
    dict, ValidateAs(metadata.EffectRow, lambda value: value)
]
PublicSound: TypeAlias = Annotated[
    dict, ValidateAs(metadata.PublicSound, lambda value: value)
]
Action: TypeAlias = Annotated[dict, ValidateAs(metadata.Action, lambda value: value)]
MenuAction: TypeAlias = Annotated[
    dict, ValidateAs(metadata.MenuAction, lambda value: value)
]
BuilderField: TypeAlias = Annotated[
    dict, ValidateAs(metadata.BuilderField, lambda value: value)
]
PlacementField: TypeAlias = Annotated[
    dict, ValidateAs(metadata.PlacementField, lambda value: value)
]
CheckpointUi: TypeAlias = Annotated[
    dict, ValidateAs(metadata.CheckpointUi, lambda value: value)
]
AuthPolicy: TypeAlias = Annotated[
    dict, ValidateAs(metadata.AuthPolicy, lambda value: value)
]
DoorTarget: TypeAlias = Annotated[
    dict, ValidateAs(metadata.DoorTarget, lambda value: value)
]
Position: TypeAlias = Annotated[
    dict, ValidateAs(metadata.Position, lambda value: value)
]
Offset: TypeAlias = Annotated[dict, ValidateAs(metadata.Offset, lambda value: value)]
EditorValue: TypeAlias = Annotated[
    dict, ValidateAs(metadata.EditorValue, lambda value: value)
]
InspectValue: TypeAlias = Annotated[
    dict, ValidateAs(metadata.InspectValue, lambda value: value)
]
ElevatorControls: TypeAlias = Annotated[
    dict, ValidateAs(metadata.ElevatorControls, lambda value: value)
]
PinPolicy: TypeAlias = Annotated[
    dict, ValidateAs(metadata.PinPolicy, lambda value: value)
]
PlatformDraft: TypeAlias = Annotated[
    dict, ValidateAs(metadata.PlatformDraft, lambda value: value)
]
TravelatorDraft: TypeAlias = Annotated[
    dict, ValidateAs(metadata.TravelatorDraft, lambda value: value)
]
InclineDraft: TypeAlias = Annotated[
    dict, ValidateAs(metadata.InclineDraft, lambda value: value)
]

COORDINATE_LIMIT = 1_000_000
CHECKPOINT_LABEL_MAX_LENGTH = 100
LIVEKIT_UNAVAILABLE_MESSAGE = "Voice is unavailable on this grid."
WorldCoordinate: TypeAlias = Annotated[
    StrictInt, Field(ge=-COORDINATE_LIMIT, le=COORDINATE_LIMIT)
]
DEFAULT_TRAVELATOR_SECONDS_PER_SQUARE = 0.10
DEFAULT_TRAVEL_TIME_MS = 200
TravelTimeMs: TypeAlias = Annotated[StrictInt, Field(ge=100, le=1000)]
TravelatorSecondsPerSquare: TypeAlias = Annotated[
    FiniteFloat, Field(strict=True, ge=0.05, le=1, multiple_of=0.01)
]

CardinalDirection: TypeAlias = Literal["north", "east", "south", "west"]
CARDINAL_VECTORS: dict[str, tuple[int, int]] = {
    "north": (0, 1),
    "east": (1, 0),
    "south": (0, -1),
    "west": (-1, 0),
}

RelativePropertyOperation: TypeAlias = Literal["previous", "next", "pageUp", "pageDown"]
FacingDeg: TypeAlias = Literal[0, 45, 90, 135, 180, 225, 270, 315]


class BasePacket(BaseModel):
    model_config = ConfigDict(extra="ignore")
    type: str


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
    """Request a server-resolved snapshot of a listed user or ground item."""

    type: Literal["teleport_to"]
    targetKind: Literal["user", "item"]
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


class ChatMessagePacket(BasePacket):
    """Internal public delivery after canonical compose parsing."""

    type: Literal["chat_message"]
    message: str = Field(min_length=1, max_length=CHAT_MESSAGE_MAX_LENGTH)


class ChatSubmitPacket(BasePacket):
    """Submit raw compose text for server-owned command parsing and delivery."""

    type: Literal["chat_submit"]
    requestId: str = Field(min_length=1, max_length=128)
    message: str = Field(max_length=CHAT_COMPOSE_MAX_LENGTH)
    privateOnly: bool = False
    targetId: str | None = Field(default=None, min_length=1, max_length=128)


class ChatSubmitResultPacket(BasePacket):
    """Correlate delivery or an actionable compose error with its original draft."""

    type: Literal["chat_submit_result"] = "chat_submit_result"
    requestId: str
    ok: bool
    message: str = ""
    private: bool = False
    action: bool = False


class PrivateMessagePacket(BasePacket):
    """Internal private delivery after canonical compose parsing."""

    type: Literal["private_message"]
    targetId: str = Field(min_length=1, max_length=128)
    message: str = Field(min_length=1, max_length=CHAT_MESSAGE_MAX_LENGTH)


class AuthRegisterPacket(BasePacket):
    type: Literal["auth_register"]
    username: str = Field(min_length=1, max_length=128)
    password: str = Field(min_length=1, max_length=256)
    email: str | None = Field(default=None, max_length=320)


class AuthLoginPacket(BasePacket):
    type: Literal["auth_login"]
    username: str = Field(min_length=1, max_length=128)
    password: str = Field(min_length=1, max_length=256)


class AuthResumePacket(BasePacket):
    type: Literal["auth_resume"]
    sessionToken: str = Field(min_length=1, max_length=512)


class AuthReconnectPacket(BasePacket):
    type: Literal["auth_reconnect"]
    reconnectToken: str = Field(min_length=1, max_length=512)


class AuthLogoutPacket(BasePacket):
    type: Literal["auth_logout"]


class WelcomeReadyPacket(BasePacket):
    type: Literal["welcome_ready"]


class LiveKitTokenRequestPacket(BasePacket):
    """Request fresh voice credentials for the current authenticated session."""

    type: Literal["livekit_token_request"]


class AdminRequest(BasePacket):
    """Correlate an administration reply with the control that submitted it."""

    requestId: str | None = None


class AdminRolesListPacket(AdminRequest):
    type: Literal["admin_roles_list"]
    userId: str | None = None


class AdminRoleCreatePacket(AdminRequest):
    type: Literal["admin_role_create"]
    name: str = Field(min_length=1, max_length=ROLE_NAME_MAX_LENGTH)


class AdminRoleUpdatePermissionsPacket(AdminRequest):
    type: Literal["admin_role_update_permissions"]
    roleId: int = Field(gt=0, strict=True)
    permission: str = Field(min_length=1)
    expectedEnabled: bool


class AdminRoleDeletePacket(AdminRequest):
    type: Literal["admin_role_delete"]
    roleId: int = Field(gt=0, strict=True)
    replacementRoleId: int = Field(gt=0, strict=True)


class AdminUsersListPacket(AdminRequest):
    type: Literal["admin_users_list"]
    action: Literal["set_role", "ban", "unban", "delete_account"] | None = None


class AdminUserSetRolePacket(AdminRequest):
    type: Literal["admin_user_set_role"]
    userId: str = Field(min_length=1, max_length=128)
    roleId: int = Field(gt=0, strict=True)


class AdminUserBanPacket(AdminRequest):
    type: Literal["admin_user_ban"]
    userId: str = Field(min_length=1, max_length=128)


class AdminUserUnbanPacket(AdminRequest):
    type: Literal["admin_user_unban"]
    userId: str = Field(min_length=1, max_length=128)


class AdminUserDeletePacket(AdminRequest):
    type: Literal["admin_user_delete"]
    userId: str = Field(min_length=1, max_length=128)


class LocatePacket(BasePacket):
    """Find the closest visible user or unheld item on the actor's elevation."""

    type: Literal["locate"]
    kind: Literal["user", "item"]


class LocatedTarget(BaseModel):
    """One target and its nearest occupied cell on this level."""

    id: str
    x: int
    y: int
    z: int
    description: str = ""


class EffectStage(BaseModel):
    """One ordered effect, with normalized controls and a reversible bypass."""

    model_config = ConfigDict(extra="forbid")
    effect: Literal[
        "echo",
        "reverb",
        "flanger",
        "low_pass",
        "high_pass",
        "distortion",
        "tremolo",
        "ring_modulation",
        "wah",
        "delay",
    ]
    value: FiniteFloat = Field(default=50.0, ge=0, le=100)
    amount: FiniteFloat = Field(default=50.0, ge=0, le=100)
    bypass: bool = False


class EffectEditorPacket(BasePacket):
    """Inspect a chain or operate on a row from its current revision."""

    type: Literal["effect_editor"]
    requestId: str = Field(max_length=100)
    target: Literal["item", "ambiance", "voice"]
    targetId: str = Field(default="", max_length=128)
    page: str = Field(default="chain", max_length=20)
    action: str = Field(default="", max_length=40)
    value: FiniteFloat | None = None
    revision: str = Field(default="", max_length=128)
    voice: list[EffectStage] = Field(default_factory=list, max_length=12)


class EffectEditorResultPacket(BasePacket):
    """Current authorized effect chain and ordered actions, including denial replies."""

    type: Literal["effect_editor_result"] = "effect_editor_result"
    requestId: str
    ok: bool
    message: str
    page: str
    title: str
    revision: str
    chain: list[EffectStage]
    rows: list[EffectRow]


class WorldReadoutPacket(BasePacket):
    """Request a current canonical description or list when its UI is opened."""

    type: Literal["world_readout"]
    requestId: str = Field(min_length=1, max_length=128)
    kind: Literal["location", "users", "items", "people", "held", "worldIssues"]


class WorldReadoutEntry(BaseModel):
    """One ordered identity with its canonical location and relative description."""

    id: str
    label: str
    x: int
    y: int
    z: int
    location: str
    direction: str
    carrying: str = ""
    presence: str = ""
    description: str


class WorldReadoutResultPacket(BasePacket):
    """Return an opening-time snapshot without repeated world-wide recomputation."""

    type: Literal["world_readout_result"] = "world_readout_result"
    requestId: str
    kind: Literal["location", "users", "items", "people", "held", "worldIssues"]
    issues: list[str] | None = None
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


class ItemAddPacket(BasePacket):
    type: Literal["item_add"]
    itemType: str = Field(min_length=1)


class ItemActionsPacket(BasePacket):
    """Request the current player's applicable actions, optionally on nearby items."""

    type: Literal["item_actions"]
    requestId: str = Field(min_length=1, max_length=128)
    itemId: str | None = None
    nearby: bool = False
    position: tuple[WorldCoordinate, WorldCoordinate, WorldCoordinate] | None = None


class ItemActionDescriptor(BaseModel):
    """One stable action and an optional optimistic concurrency revision."""

    id: str
    label: str
    tooltip: str
    expectedRevision: int | None = None


class ItemActionsResultPacket(BasePacket):
    """Correlated action projection for each requested item."""

    type: Literal["item_actions_result"] = "item_actions_result"
    requestId: str
    items: dict[str, list[ItemActionDescriptor]]
    itemOrder: list[str] = Field(default_factory=list)
    defaultUseItemId: str | None = None


class ItemPickupPacket(BasePacket):
    type: Literal["item_pickup"]
    itemId: str


class ItemDuplicatePacket(BasePacket):
    """Copy an accessible item into a new independently owned instance."""

    type: Literal["item_duplicate"]
    itemId: str


class ItemDropPacket(BasePacket):
    type: Literal["item_drop"]
    itemId: str


class ItemDeletePacket(BasePacket):
    type: Literal["item_delete"]
    itemId: str


class ItemTransferPacket(BasePacket):
    type: Literal["item_transfer"]
    itemId: str
    targetUserId: str


class ItemTransferTargetsPacket(BasePacket):
    type: Literal["item_transfer_targets"]
    itemId: str


class ItemHandPacket(BasePacket):
    """Hand a carried item to an eligible user without changing ownership."""

    type: Literal["item_hand"]
    itemId: str
    targetUserId: str


class ItemHandTargetsPacket(BasePacket):
    """Request currently eligible recipients for a carried item."""

    type: Literal["item_hand_targets"]
    itemId: str


class ItemUsePacket(BasePacket):
    type: Literal["item_use"]
    itemId: str


class ItemInteractionAction(BaseModel):
    """Opaque plugin action, echoed unchanged by presentation clients."""

    id: str = Field(min_length=1, max_length=128)
    data: dict[str, str] = Field(default_factory=dict, max_length=16)


class ItemInteractionRow(BaseModel):
    """Accessible row or shortcut in a server-authored interaction."""

    id: str
    label: str
    tooltip: str
    action: ItemInteractionAction
    shortcut: str = ""


class ItemInteractionView(BaseModel):
    """Common list, text entry and default-No confirmation presentation."""

    id: str
    kind: Literal["list", "text", "confirm"]
    title: str
    message: str = ""
    rows: list[ItemInteractionRow] = Field(default_factory=list)
    commands: list[ItemInteractionRow] = Field(default_factory=list)
    back: ItemInteractionAction | None = None
    refresh: ItemInteractionAction | None = None
    submit: ItemInteractionAction | None = None
    value: str = ""
    maxLength: int = Field(default=1000, ge=1, le=10000)
    submitLabel: str = "Save"
    label: str = "Text"
    requiresProximity: bool = Field(default=True, exclude=True)


class ItemInteractionPacket(BasePacket):
    """Return an opaque action selected from a plugin-authored view."""

    type: Literal["item_interaction"]
    itemId: str
    sessionId: str | None = None
    requestId: str = Field(min_length=1, max_length=128)
    action: ItemInteractionAction
    value: str | None = Field(default=None, max_length=10000)


class ItemInteractionResultPacket(BasePacket):
    """Correlated interaction feedback and the next accessible view."""

    type: Literal["item_interaction_result"]
    itemId: str
    requestId: str | None = None
    ok: bool
    message: str = ""
    view: ItemInteractionView | None = None
    close: bool = False
    sessionId: str | None = None


class ItemSessionExitPacket(BasePacket):
    """Retire only the view or piano session explicitly exited by the client."""

    type: Literal["item_session_exit"]
    itemId: str
    sessionId: str = Field(min_length=1, max_length=128)


class ItemSessionClosedPacket(BasePacket):
    """Close one matching session without dismissing a newer view or property draft."""

    type: Literal["item_session_closed"] = "item_session_closed"
    itemId: str
    sessionId: str
    kind: Literal["interaction", "piano"]
    reason: str = ""


class ElevatorSelectFloorPacket(BasePacket):
    """Request a configured stop from inside an elevator."""

    type: Literal["elevator_select_floor"]
    itemId: str
    z: WorldCoordinate


class ItemPlaybackActionPacket(BasePacket):
    """Request one action on the current shared playback selection."""

    type: Literal["item_playback_action"]
    itemId: str = Field(max_length=80)
    action: Literal["next", "previous", "repeat", "shuffle"]
    expectedRevision: StrictInt = Field(ge=1)


class ItemSecondaryUsePacket(BasePacket):
    type: Literal["item_secondary_use"]
    itemId: str


class ItemPianoNotePacket(BasePacket):
    """Press a base MIDI pitch or release an accepted key using its identity."""

    type: Literal["item_piano_note"]
    itemId: str
    sessionId: str = Field(min_length=1, max_length=128)
    keyId: str = Field(min_length=1, max_length=32)
    midi: int = Field(ge=0, le=127)
    on: bool


class ItemPianoRecordingPacket(BasePacket):
    """Apply a control from one currently open piano session."""

    type: Literal["item_piano_recording"]
    itemId: str
    sessionId: str = Field(min_length=1, max_length=128)
    action: Literal[
        "toggle_record",
        "playback",
        "stop_playback",
        "stop_record",
        "demo",
        "stop_demo",
        "controls",
    ]


class ItemFieldEdit(BaseModel):
    """An absolute edit of a revision, or a relative edit of the current value."""

    field: str = Field(min_length=1, max_length=80)
    operation: Literal["set"] | RelativePropertyOperation
    value: str | int | float | bool | None = None
    expectedVersion: int | None = Field(default=None, ge=0)


class ItemUpdatePacket(BasePacket):
    """Submit exactly one projected field intent against the current item."""

    model_config = ConfigDict(extra="forbid")
    type: Literal["item_update"]
    itemId: str
    requestId: str | None = Field(default=None, max_length=128)
    fieldEdit: ItemFieldEdit


class StructureAddWallPacket(BasePacket):
    """Request a one-edge wall from a configured preset beside the builder."""

    type: Literal["structure_add_wall"]
    requestId: str | None = None
    preset: str = Field(min_length=1, max_length=40)
    direction: Literal["north", "south", "east", "west"]


class StructureResizeWallPacket(BasePacket):
    """Move one endpoint of an existing wall run by one grid edge."""

    type: Literal["structure_resize_wall"]
    requestId: str | None = None
    structureId: str
    endpoint: Literal["start", "end"]
    delta: Literal[-1, 1]


class StructureSlideWallPacket(BasePacket):
    """Translate a complete wall run by one perpendicular grid edge."""

    type: Literal["structure_slide_wall"]
    requestId: str | None = None
    structureId: str
    delta: Literal[-1, 1]


class StructureRotateWallPacket(BasePacket):
    """Rotate a wall run around its canonical start coordinate."""

    type: Literal["structure_rotate_wall"]
    requestId: str | None = None
    structureId: str
    orientation: Literal["horizontal", "vertical"]


class StructureUpdateWallPacket(BasePacket):
    """Update editable properties or reapply a preset to a wall run."""

    type: Literal["structure_update_wall"]
    requestId: str | None = None
    structureId: str
    preset: str | None = Field(default=None, min_length=1, max_length=40)
    soundTransmission: float | None = Field(default=None, ge=0.0, le=1.0)
    occlusionLowpassHz: int | None = Field(default=None, ge=20, le=20_000)
    contactSound: str | None = Field(default=None, max_length=200)


class StructureDeletePacket(BasePacket):
    """Delete one complete world structure."""

    type: Literal["structure_delete"]
    requestId: str | None = None
    structureId: str
    expectedRevision: str | None = Field(default=None, min_length=1, max_length=128)


class DoorActionPacket(BasePacket):
    """Edit or operate one wall-attached door; secrets are never reflected."""

    type: Literal["door_action"]
    structureId: str
    doorId: str | None = None
    action: Literal[
        "add",
        "update",
        "remove",
        "interact",
        "open",
        "close",
        "lock",
        "unlock",
        "keypad_begin",
        "keypad_digit",
        "keypad_submit",
        "keypad_cancel",
    ]
    manualLock: bool = False
    requestId: str | None = Field(default=None, min_length=1, max_length=128)
    keypadSessionId: str | None = Field(default=None, min_length=1, max_length=128)
    interactionRequestId: str | None = Field(default=None, min_length=1, max_length=128)
    offset: StrictInt | None = Field(default=None, ge=0)
    title: str | None = Field(default=None, min_length=1, max_length=80)
    unlockMode: Literal["none", "keypad"] | None = None
    keypadSides: Literal["both", "negative", "positive"] | None = None
    pinRequiredFor: Literal["unlock", "lock", "both"] | None = None
    unlockTimeoutSeconds: StrictInt | None = Field(default=None, ge=0, le=300)
    pin: str | None = Field(default=None, max_length=PIN_MAX_LENGTH, repr=False)
    digit: str | None = Field(default=None, max_length=1, repr=False)
    keypadAction: Literal["lock", "unlock"] | None = None
    revision: StrictInt | None = Field(default=None, ge=0)


class AmbianceAddPacket(BasePacket):
    """Request one default one-cell ambiance at the caller's position."""

    type: Literal["ambiance_add"]
    requestId: str | None = None


class AmbianceUpdatePacket(BasePacket):
    """Update editable properties on one ambiance region."""

    type: Literal["ambiance_update"]
    requestId: str | None = None
    ambianceId: str
    name: str | None = Field(default=None, max_length=100)
    soundId: str | None = Field(default=None, max_length=128)
    volume: StrictInt | None = Field(default=None, ge=0, le=100)
    fadeDistance: FiniteFloat | None = Field(default=None, ge=0.0, le=100.0)


class AmbianceResizePacket(BasePacket):
    """Move one edge of an ambiance rectangle by one cell."""

    type: Literal["ambiance_resize"]
    requestId: str | None = None
    ambianceId: str
    edge: Literal["west", "east", "south", "north"]
    delta: Literal[-1, 1]


class AmbianceSlidePacket(BasePacket):
    """Translate an ambiance rectangle by one cell along one axis."""

    type: Literal["ambiance_slide"]
    requestId: str | None = None
    ambianceId: str
    axis: Literal["x", "y"]
    delta: Literal[-1, 1]


class AmbianceDeletePacket(BasePacket):
    """Delete one complete ambiance region."""

    type: Literal["ambiance_delete"]
    requestId: str | None = None
    ambianceId: str
    expectedRevision: str | None = Field(default=None, min_length=1, max_length=128)


class RegionAddPacket(BasePacket):
    """Request one default one-cell region at the caller's position."""

    type: Literal["region_add"]
    requestId: str | None = None


class RegionUpdatePacket(BasePacket):
    """Update editable properties on one named region."""

    type: Literal["region_update"]
    requestId: str | None = None
    regionId: str
    name: str | None = Field(default=None, max_length=100)
    field: str | None = Field(default=None, min_length=1, max_length=80)
    value: str | int | float | bool | None = None
    operation: RelativePropertyOperation | None = None
    expectedRevision: str | None = Field(default=None, min_length=1, max_length=128)


class RegionResizePacket(BasePacket):
    """Move one edge of an region rectangle by one cell."""

    type: Literal["region_resize"]
    requestId: str | None = None
    regionId: str
    edge: Literal["west", "east", "south", "north"]
    delta: Literal[-1, 1]


class RegionSlidePacket(BasePacket):
    """Translate an region rectangle by one cell along one axis."""

    type: Literal["region_slide"]
    requestId: str | None = None
    regionId: str
    axis: Literal["x", "y"]
    delta: Literal[-1, 1]


class RegionDeletePacket(BasePacket):
    """Delete one complete named region."""

    type: Literal["region_delete"]
    requestId: str | None = None
    regionId: str
    expectedRevision: str | None = Field(default=None, min_length=1, max_length=128)


class TravelatorAuthoringPacket(BasePacket):
    """Project or apply one semantic authoring field using canonical geometry."""

    type: Literal["travelator_authoring"]
    action: Literal["new", "inspect", "set", "create"]
    requestId: str = Field(min_length=1, max_length=128)
    travelatorId: str | None = None
    draft: dict[str, object] | None = None
    field: str | None = None
    value: str | int | float | bool | None = None
    operation: RelativePropertyOperation | None = None
    expectedRevision: str | None = None


class TravelatorAddPacket(BasePacket):
    """Create a straight travelator whose ordered endpoints set its direction."""

    type: Literal["travelator_add"]
    requestId: str | None = Field(default=None, max_length=128)
    name: str = Field(default="Travelator", min_length=1, max_length=100)
    floorZ: WorldCoordinate
    startX: WorldCoordinate
    startY: WorldCoordinate
    endX: WorldCoordinate
    endY: WorldCoordinate
    secondsPerSquare: TravelatorSecondsPerSquare = DEFAULT_TRAVELATOR_SECONDS_PER_SQUARE


class TravelatorUpdatePacket(BasePacket):
    """Replace selected authored travelator properties."""

    type: Literal["travelator_update"]
    requestId: str | None = Field(default=None, max_length=128)
    travelatorId: str
    name: str | None = Field(default=None, min_length=1, max_length=100)
    floorZ: WorldCoordinate | None = None
    startX: WorldCoordinate | None = None
    startY: WorldCoordinate | None = None
    endX: WorldCoordinate | None = None
    endY: WorldCoordinate | None = None
    secondsPerSquare: TravelatorSecondsPerSquare | None = None


class TravelatorDeletePacket(BasePacket):
    """Delete a travelator while leaving its standing platform intact."""

    type: Literal["travelator_delete"]
    requestId: str | None = Field(default=None, max_length=128)
    travelatorId: str
    expectedRevision: str | None = Field(default=None, min_length=1, max_length=128)


class InclineAuthoringPacket(BasePacket):
    """Project or apply one semantic incline authoring field."""

    type: Literal["incline_authoring"]
    action: Literal["new", "inspect", "set", "create"]
    requestId: str = Field(min_length=1, max_length=128)
    inclineId: str | None = None
    draft: dict[str, object] | None = None
    field: str | None = None
    value: str | int | float | bool | None = None
    operation: RelativePropertyOperation | None = None
    expectedRevision: str | None = None


class InclineDeletePacket(BasePacket):
    """Delete an incline while leaving the platforms it joins intact."""

    type: Literal["incline_delete"]
    requestId: str | None = Field(default=None, max_length=128)
    inclineId: str
    expectedRevision: str | None = Field(default=None, min_length=1, max_length=128)


class PlatformNewPacket(BasePacket):
    """Request a server-positioned draft and its editable field definitions."""

    type: Literal["platform_new"]
    requestId: str = Field(min_length=1, max_length=128)


class PlatformAddPacket(BasePacket):
    """Create a flat platform from validated inclusive corners."""

    type: Literal["platform_add"]
    requestId: str | None = Field(default=None, max_length=128)
    name: str = Field(default="Platform", min_length=1, max_length=100)
    startX: WorldCoordinate
    startY: WorldCoordinate
    endX: WorldCoordinate
    endY: WorldCoordinate
    z: WorldCoordinate
    footstepSet: str = Field(
        default="default",
        min_length=1,
        max_length=100,
        pattern=r"^[A-Za-z0-9][A-Za-z0-9_-]*$",
    )
    teleportable: bool = True
    travelTimeMs: TravelTimeMs = DEFAULT_TRAVEL_TIME_MS


class PlatformUpdatePacket(BasePacket):
    """Replace supplied properties on an existing flat platform."""

    type: Literal["platform_update"]
    requestId: str | None = Field(default=None, max_length=128)
    platformId: str
    name: str | None = Field(default=None, min_length=1, max_length=100)
    startX: WorldCoordinate | None = None
    startY: WorldCoordinate | None = None
    endX: WorldCoordinate | None = None
    endY: WorldCoordinate | None = None
    z: WorldCoordinate | None = None
    footstepSet: str | None = Field(
        default=None,
        min_length=1,
        max_length=100,
        pattern=r"^[A-Za-z0-9][A-Za-z0-9_-]*$",
    )
    teleportable: bool | None = None
    travelTimeMs: TravelTimeMs | None = None
    field: str | None = Field(default=None, min_length=1, max_length=80)
    value: str | int | float | bool | None = None
    operation: RelativePropertyOperation | None = None
    expectedRevision: str | None = Field(default=None, min_length=1, max_length=128)


class PlatformDeletePacket(BasePacket):
    """Remove one platform after validating dependent world objects."""

    type: Literal["platform_delete"]
    requestId: str | None = Field(default=None, max_length=128)
    platformId: str
    expectedRevision: str | None = Field(default=None, min_length=1, max_length=128)


class CheckpointActionPacket(BasePacket):
    """Request durable capture, paged browsing, preview, or confirmed restore."""

    type: Literal["checkpoint_action"]
    action: Literal["capture", "list", "preview", "restore"]
    requestId: str | None = Field(default=None, min_length=1, max_length=100)
    label: str = Field(default="", max_length=CHECKPOINT_LABEL_MAX_LENGTH)
    checkpointId: str | None = Field(default=None, min_length=1, max_length=100)
    page: int = Field(default=0, ge=0, le=100000)
    worldRevision: str | None = Field(default=None, min_length=1, max_length=128)


class BuilderAuthoringPacket(BasePacket):
    """Request a revision-bound semantic wall, door or ambiance edit."""

    type: Literal["builder_authoring"]
    requestId: str = Field(min_length=1, max_length=128)
    kind: Literal["wall", "door", "ambiance"]
    action: Literal["inspect", "set", "create"]
    targetId: str | None = Field(default=None, min_length=1, max_length=128)
    parentId: str | None = Field(default=None, min_length=1, max_length=128)
    expectedRevision: str | None = Field(default=None, min_length=1, max_length=128)
    field: str | None = Field(default=None, min_length=1, max_length=80)
    value: str | int | float | bool | None = None
    operation: RelativePropertyOperation | None = None
    pin: str | None = Field(default=None, max_length=PIN_MAX_LENGTH, repr=False)


class BuilderAuthoringResultPacket(BasePacket):
    """Return only public entity fields, ordered controls and an opaque revision."""

    type: Literal["builder_authoring_result"] = "builder_authoring_result"
    requestId: str
    kind: Literal["wall", "door", "ambiance"]
    action: Literal["inspect", "set", "create"]
    ok: bool
    message: str = ""
    pinSetupRequired: bool = False
    targetId: str | None = None
    parentId: str | None = None
    entity: dict | None = None
    fields: list[BuilderField] | None = None
    revision: str | None = None
    placement: PlacementField | None = None


class CommandMenuRequestPacket(BasePacket):
    """Request current command rows for this client's supported semantic actions."""

    type: Literal["command_menu"]
    requestId: str = Field(min_length=1, max_length=128)
    supportedIds: list[Annotated[str, Field(min_length=1, max_length=80)]] = Field(
        max_length=100
    )
    localFacts: dict[str, bool] = Field(default_factory=dict, max_length=8)


CommandAccess = dict[str, Literal[True] | str]


TextCommand = Literal["editNickname", "openChat", "openPrivateChat"]


class CommandTextRequestPacket(BasePacket):
    """Request the current text field for an offered grid command."""

    type: Literal["command_text_request"]
    requestId: str = Field(min_length=1, max_length=128)
    commandId: TextCommand
    targetId: str | None = Field(default=None, min_length=1, max_length=128)


class CommandTextPrompt(BaseModel):
    """Presentation and draft constraints supplied at the time of opening."""

    title: str
    label: str
    initial: str
    maxLength: int
    submitLabel: str


class CommandTextResultPacket(BasePacket):
    """Correlated prompt or the grid's current denial."""

    type: Literal["command_text_result"] = "command_text_result"
    requestId: str
    commandId: TextCommand
    ok: bool
    prompt: CommandTextPrompt | None = None
    message: str | None = None


class CommandAccessPacket(BasePacket):
    """Replace the session's normal command grants after an ownership change."""

    type: Literal["command_access"] = "command_access"
    commandAccess: CommandAccess


class CommandMenuResultPacket(BasePacket):
    """Ordered current command descriptions projected by the grid."""

    type: Literal["command_menu_result"] = "command_menu_result"
    requestId: str
    actions: list[MenuAction]


class GridSettingsPacket(BasePacket):
    """Inspect or submit one field in the live grid settings editor."""

    type: Literal["grid_settings"]
    requestId: str = Field(min_length=1, max_length=128)
    action: Literal["inspect", "set"]
    field: str | None = Field(default=None, max_length=80)
    value: str | None = Field(default=None, max_length=2000)
    expectedRevision: StrictInt | None = Field(default=None, ge=0)


class GridSettingsResultPacket(BasePacket):
    """Current editable settings or a denial for a matching request."""

    type: Literal["grid_settings_result"] = "grid_settings_result"
    requestId: str
    action: Literal["inspect", "set"]
    ok: bool
    message: str
    revision: int | None = None
    fields: list[BuilderField] = Field(default_factory=list)
    values: dict[str, str] = Field(default_factory=dict)


ClientPacket = (
    SoundLibraryRequest
    | CommandMenuRequestPacket
    | CommandTextRequestPacket
    | GridSettingsPacket
    | BuilderAuthoringPacket
    | MovePacket
    | ClimbPacket
    | TurnPacket
    | TeleportToPacket
    | UpdateNicknamePacket
    | ChatSubmitPacket
    | AuthRegisterPacket
    | AuthLoginPacket
    | AuthResumePacket
    | AuthReconnectPacket
    | AuthLogoutPacket
    | WelcomeReadyPacket
    | LiveKitTokenRequestPacket
    | AdminRolesListPacket
    | AdminRoleCreatePacket
    | AdminRoleUpdatePermissionsPacket
    | AdminRoleDeletePacket
    | AdminUsersListPacket
    | AdminUserSetRolePacket
    | AdminUserBanPacket
    | AdminUserUnbanPacket
    | AdminUserDeletePacket
    | LocatePacket
    | WorldReadoutPacket
    | EffectEditorPacket
    | PingPacket
    | ItemAddPacket
    | ItemDuplicatePacket
    | ItemActionsPacket
    | ItemPickupPacket
    | ItemDropPacket
    | ItemDeletePacket
    | ItemTransferPacket
    | ItemTransferTargetsPacket
    | ItemHandPacket
    | ItemHandTargetsPacket
    | ItemUsePacket
    | ItemInteractionPacket
    | ItemSessionExitPacket
    | ItemSecondaryUsePacket
    | ItemPlaybackActionPacket
    | ElevatorSelectFloorPacket
    | ItemPianoNotePacket
    | ItemPianoRecordingPacket
    | ItemUpdatePacket
    | StructureAddWallPacket
    | StructureResizeWallPacket
    | StructureSlideWallPacket
    | StructureRotateWallPacket
    | StructureUpdateWallPacket
    | StructureDeletePacket
    | DoorActionPacket
    | AmbianceAddPacket
    | AmbianceUpdatePacket
    | AmbianceResizePacket
    | AmbianceSlidePacket
    | AmbianceDeletePacket
    | RegionAddPacket
    | RegionUpdatePacket
    | RegionResizePacket
    | RegionSlidePacket
    | RegionDeletePacket
    | TravelatorAuthoringPacket
    | TravelatorAddPacket
    | TravelatorUpdatePacket
    | TravelatorDeletePacket
    | InclineAuthoringPacket
    | InclineDeletePacket
    | CheckpointActionPacket
    | PlatformNewPacket
    | PlatformAddPacket
    | PlatformUpdatePacket
    | PlatformDeletePacket
)


class RemoteUser(BaseModel):
    id: str
    userId: str | None = None
    nickname: str
    x: int
    y: int
    z: int
    facingDeg: FacingDeg
    acousticZoneId: str
    ridingTravelatorId: str | None = None


class WelcomePacket(BasePacket):
    """Version preflight or the final complete snapshot at world admission."""

    type: Literal["welcome"]
    preflight: bool = False
    doorActions: list[DoorTarget] | None = None
    id: str
    player: RemoteUser
    users: list[RemoteUser]
    items: (
        Annotated[
            list[dict],
            BeforeValidator(
                lambda rows: entity_rows(lambda: WorldItem, rows),
                json_schema_input_type=list["WorldItem"],
            ),
        ]
        | None
    ) = None
    structures: (
        Annotated[
            list[dict],
            BeforeValidator(
                lambda rows: entity_rows(lambda: WallStructure, rows),
                json_schema_input_type=list["WallStructure"],
            ),
        ]
        | None
    ) = None
    ambiances: (
        Annotated[
            list[dict],
            BeforeValidator(
                lambda rows: entity_rows(lambda: AmbianceRegion, rows),
                json_schema_input_type=list["AmbianceRegion"],
            ),
        ]
        | None
    ) = None
    regions: (
        Annotated[
            list[dict],
            BeforeValidator(
                lambda rows: entity_rows(lambda: NamedRegion, rows),
                json_schema_input_type=list["NamedRegion"],
            ),
        ]
        | None
    ) = None
    travelators: (
        Annotated[
            list[dict],
            BeforeValidator(
                lambda rows: entity_rows(lambda: Travelator, rows),
                json_schema_input_type=list["Travelator"],
            ),
        ]
        | None
    ) = None
    inclines: (
        Annotated[
            list[dict],
            BeforeValidator(
                lambda rows: entity_rows(lambda: Incline, rows),
                json_schema_input_type=list["Incline"],
            ),
        ]
        | None
    ) = None
    platforms: (
        Annotated[
            list[dict],
            BeforeValidator(
                lambda rows: entity_rows(lambda: Platform, rows),
                json_schema_input_type=list["Platform"],
            ),
        ]
        | None
    ) = None
    worldConfig: WorldConfig | None = None
    uiDefinitions: UiDefinitions | None = None
    serverInfo: ServerInfo | None = None
    auth: SessionAuth | None = None


class GridBrandingPacket(BasePacket):
    """Public branding shared with connected players and the pre-login page."""

    type: Literal["grid_branding"] = "grid_branding"
    gridName: str
    welcomeMessage: str


class AuthRequiredPacket(BasePacket):
    type: Literal["auth_required"]
    message: str
    authPolicy: AuthPolicy | None = None
    gridName: str | None = None
    welcomeMessage: str | None = None
    serverVersion: str | None = None
    expectedClientRevision: str | None = None


class AuthResultPacket(BasePacket):
    type: Literal["auth_result"]
    ok: bool
    message: str
    clearResumeHint: bool | None = None
    sessionToken: str | None = None
    reconnectToken: str | None = None
    username: str | None = None
    role: str | None = None
    voiceSendAllowed: bool | None = None
    adminMenuActions: list[Action] | None = None
    nickname: str | None = None
    authPolicy: AuthPolicy | None = None


class SessionReplacedPacket(BasePacket):
    """Terminal notification after another password login replaces this connection."""

    type: Literal["session_replaced"] = "session_replaced"
    message: str = "You were signed out because this account logged in elsewhere."


class AuthPermissionsPacket(BasePacket):
    type: Literal["auth_permissions"]
    role: str
    voiceSendAllowed: bool
    commandAccess: CommandAccess | None = None
    builderMenu: list[BuilderField] | None = None
    checkpointUi: CheckpointUi | None = None
    userActions: list[Action] | None = None
    adminMenuActions: list[Action] | None = None


class UserLeftPacket(BasePacket):
    type: Literal["user_left"]
    id: str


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


class LiveKitTokenPacket(BasePacket):
    """Short-lived LiveKit credentials for one authenticated browser session."""

    type: Literal["livekit_token"]
    token: str
    url: str


class LiveKitUnavailablePacket(BasePacket):
    """Tell an authenticated client that this grid has no voice service configured."""

    type: Literal["livekit_unavailable"] = "livekit_unavailable"
    message: str = LIVEKIT_UNAVAILABLE_MESSAGE


class BroadcastChatMessagePacket(BasePacket):
    type: Literal["chat_message"]
    message: str
    senderId: str | None = None
    senderNickname: str | None = None
    system: bool = False
    sound: Literal["notify"] | None = None
    action: bool = False


class PrivateMessageDeliveryPacket(BasePacket):
    """Deliver one private line to its sender or intended recipient."""

    type: Literal["private_message"]
    direction: Literal["incoming", "outgoing"]
    peerNickname: str
    message: str


class PongPacket(BasePacket):
    type: Literal["pong"]
    clientSentAt: int


class NicknameResultPacket(BasePacket):
    type: Literal["nickname_result"]
    accepted: bool
    requestedNickname: str
    effectiveNickname: str
    reason: str | None = None


class ElevatorAcousticPhase(BaseModel):
    """A server-sampled door timeline, advanced locally after receipt."""

    id: int
    state: Literal["opening", "arriving", "closing"]
    elapsedMs: int = Field(ge=0)
    durationMs: float = Field(gt=0)


class VoiceAcousticBarrier(BaseModel):
    """One grid-selected cabin barrier, interpolated on its supplied timeline."""

    soundTransmission: float = Field(ge=0, le=1)
    occlusionLowpassHz: float = Field(ge=20, le=20_000)
    strength: float = Field(ge=0, le=1)
    phase: ElevatorAcousticPhase | None = None


class VoiceAcousticSource(BaseModel):
    """An eligible microphone source and its grid-owned transmission plan."""

    id: str
    gain: float = Field(ge=0, le=1)
    lowpassHz: float = Field(ge=20, le=20_000)
    barriers: list[VoiceAcousticBarrier]


class VoiceAcousticsPacket(BasePacket):
    """Replace a listener's eligible sources and a publisher's allowed listeners."""

    type: Literal["voice_acoustics"] = "voice_acoustics"
    sources: list[VoiceAcousticSource]
    allowedListenerIds: list[str]


class ItemSoundPlayback(BaseModel):
    """Current server-selected source and timing for a placed item."""

    kind: Literal["recording", "stream", "playlist"]
    url: str | None = None
    entryKind: Literal["recording", "stream"] | None = None
    sequence: int | None = None
    actionRevision: int | None = None
    elapsedMs: int = 0
    duration: float | None = None
    entryName: str | None = None
    repeat: Literal["off", "one", "all"] | None = None
    shuffle: bool | None = None


class WorldItem(BaseModel):
    id: str
    type: str = Field(min_length=1)
    title: str
    x: int
    y: int
    z: int
    endX: StrictInt | None = None
    endY: StrictInt | None = None
    endZ: StrictInt | None = None
    createdBy: str
    createdByName: str
    updatedBy: str
    updatedByName: str
    createdAt: int
    updatedAt: int
    version: int
    capabilities: list[str]
    useSound: str | None = None
    emitSound: str | None = None
    soundPlayback: ItemSoundPlayback | None = None
    params: dict
    carrierId: str | None = None
    display: dict[str, str] | None = None
    elevatorAcousticPhase: ElevatorAcousticPhase | None = None
    elevatorTravelZ: int | None = None
    editorFields: list[ItemEditorValue] | None = None
    inspectFields: list[InspectValue] | None = None
    pianoPitchMap: list[Annotated[int, Field(ge=0, le=127)]] | None = Field(
        default=None, min_length=128, max_length=128
    )
    elevatorControls: ElevatorControls | None = None
    occupiedOffsets: list[Offset] = Field(default_factory=lambda: [{"x": 0, "y": 0}])


class PersistedWorldItem(BaseModel):
    model_config = ConfigDict(extra="ignore")
    id: str
    type: str = Field(min_length=1)
    title: str
    x: int
    y: int
    z: int = 0
    endX: StrictInt | None = None
    endY: StrictInt | None = None
    endZ: StrictInt | None = None
    createdBy: str
    createdByName: str | None = None
    updatedBy: str | None = None
    updatedByName: str | None = None
    createdAt: int
    updatedAt: int
    version: int
    params: dict
    carrierId: str | None = None


class ItemUpsertPacket(BasePacket):
    type: Literal["item_upsert"]
    item: WorldItem


class ItemRemovePacket(BasePacket):
    type: Literal["item_remove"]
    itemId: str


class WallDoor(BaseModel):
    """Client-safe authored properties and current state of one doorway."""

    id: str
    offset: StrictInt = Field(ge=0)
    title: str = Field(default="Door", min_length=1, max_length=80)
    isOpen: bool = False
    isLocked: bool = False
    unlockMode: Literal["none", "keypad"] = "none"
    keypadSides: Literal["both", "negative", "positive"] = "both"
    pinRequiredFor: Literal["unlock", "lock", "both"] = "unlock"
    unlockTimeoutSeconds: StrictInt = Field(default=10, ge=0, le=300)
    unlockDeadlineMs: StrictInt | None = None
    hasPin: bool = False
    revision: StrictInt = Field(default=0, ge=0)
    listEntry: Action | None = None


class FootstepSet(BaseModel):
    """One installed footstep directory and its client-safe sample URLs."""

    id: str
    title: str
    urls: list[str]


class BuilderProjection(BaseModel):
    """Current server-owned editor fields and an opaque entity revision."""

    revision: str
    fields: list[BuilderField]


class Platform(BaseModel):
    """One named flat standing surface with inclusive integer coordinates."""

    id: str = Field(min_length=1, max_length=128)
    name: str = Field(min_length=1, max_length=100)
    startX: WorldCoordinate
    startY: WorldCoordinate
    endX: WorldCoordinate
    endY: WorldCoordinate
    z: WorldCoordinate
    footstepSet: str = Field(
        default="default",
        min_length=1,
        max_length=100,
        pattern=r"^[A-Za-z0-9][A-Za-z0-9_-]*$",
    )
    teleportable: bool = True
    travelTimeMs: TravelTimeMs = DEFAULT_TRAVEL_TIME_MS
    editor: BuilderProjection | None = None
    sortKey: str | None = None
    listEntry: Action | None = None

    def contains(self, x: int, y: int, z: int) -> bool:
        """Return whether the cell lies on this platform, including its edges."""
        return (
            self.z == z
            and self.startX <= x <= self.endX
            and self.startY <= y <= self.endY
        )


class PlatformUpsertPacket(BasePacket):
    """Publish complete platform geometry."""

    type: Literal["platform_upsert"]
    platform: Platform


class PlatformRemovePacket(BasePacket):
    """Publish removal of one platform."""

    type: Literal["platform_remove"]
    platformId: str


class PlatformActionResultPacket(BasePacket):
    """Acknowledge a platform mutation with compact status feedback."""

    type: Literal["platform_action_result"]
    requestId: str | None = None
    ok: bool
    message: str
    platformId: str | None = None
    draft: PlatformDraft | None = None
    fields: list[BuilderField] | None = None


class WallStructure(BaseModel):
    """One editable wall run stored separately from world items."""

    id: str
    floorZ: int
    startX: int
    startY: int
    orientation: Literal["horizontal", "vertical"]
    length: int = Field(ge=1)
    title: str = Field(default="Wall", min_length=1, max_length=80)
    movementBlocked: bool = True
    soundTransmission: float = Field(default=0.0, ge=0.0, le=1.0)
    occlusionLowpassHz: int = Field(default=800, ge=20, le=20_000)
    height: int = Field(default=40, ge=0)
    preset: str = Field(default="solid", min_length=1, max_length=40)
    contactSound: str = "/sounds/wall.ogg"
    doors: list[WallDoor] = Field(default_factory=list)
    sortKey: str | None = None
    listEntry: Action | None = None
    doorActions: list[Action] | None = None


class AmbianceRegion(BaseModel):
    """Server-owned inclusive rectangle carrying one looping sound source."""

    id: str = Field(min_length=1, max_length=128)
    name: str = Field(min_length=1, max_length=100)
    soundId: str = Field(min_length=1, max_length=128)
    floorZ: WorldCoordinate
    startX: WorldCoordinate
    startY: WorldCoordinate
    endX: WorldCoordinate
    endY: WorldCoordinate
    volume: StrictInt = Field(default=25, ge=0, le=100)
    fadeDistance: FiniteFloat = Field(default=5.0, ge=0.0, le=100.0)
    effects: list[EffectStage] = Field(default_factory=list, max_length=12)
    sortKey: str | None = None
    listEntry: Action | None = None


class NamedRegion(BaseModel):
    """Server-owned inclusive rectangle describing a named place."""

    id: str = Field(min_length=1, max_length=128)
    name: str = Field(min_length=1, max_length=100)
    floorZ: WorldCoordinate
    startX: WorldCoordinate
    startY: WorldCoordinate
    endX: WorldCoordinate
    endY: WorldCoordinate
    editor: BuilderProjection | None = None
    sortKey: str | None = None
    listEntry: Action | None = None


class Travelator(BaseModel):
    """One-cell-wide straight moving sidewalk with ordered endpoints."""

    id: str = Field(min_length=1, max_length=128)
    name: str = Field(min_length=1, max_length=100)
    floorZ: WorldCoordinate
    startX: WorldCoordinate
    startY: WorldCoordinate
    endX: WorldCoordinate
    endY: WorldCoordinate
    secondsPerSquare: TravelatorSecondsPerSquare = DEFAULT_TRAVELATOR_SECONDS_PER_SQUARE
    sortKey: str | None = None
    listEntry: Action | None = None

    def contains(self, x: int, y: int, z: int) -> bool:
        """Return whether a world cell belongs to the inclusive belt."""
        return (
            z == self.floorZ
            and min(self.startX, self.endX) <= x <= max(self.startX, self.endX)
            and min(self.startY, self.endY) <= y <= max(self.startY, self.endY)
        )

    @property
    def direction(self) -> tuple[int, int]:
        """Return the cardinal movement vector from entrance to exit."""
        return (
            (self.endX > self.startX) - (self.endX < self.startX),
            (self.endY > self.startY) - (self.endY < self.startY),
        )


class Incline(BaseModel):
    """Straight walkable slope joining two platforms in one cardinal direction.

    Builders specify a starting endpoint and a signed change in height. Walking
    uses the physical lower and upper endpoints regardless of authoring direction.
    Progress `d` counts steps from the lower endpoint (`0`) to the
    upper endpoint (`travelSteps`). Each step has an authored horizontal length and height change. Coordinates derive from `d` in integer
    tenths, so walking back and forth never accumulates rounding.
    """

    id: str = Field(min_length=1, max_length=128)
    name: Annotated[
        str, StringConstraints(strip_whitespace=True, min_length=1, max_length=100)
    ]
    startX: WorldCoordinate
    startY: WorldCoordinate
    startZ: WorldCoordinate
    direction: CardinalDirection
    length: StrictInt = Field(ge=1, le=1000)
    stepLengthTenths: StrictInt = Field(default=10, ge=0, le=100)
    entryEnds: Literal["both", "start", "end", "none"] = "both"
    heightChangeTenths: StrictInt = Field(ge=-1000, le=1000)
    travelTimeMs: TravelTimeMs = DEFAULT_TRAVEL_TIME_MS
    sortKey: str | None = None
    listEntry: Action | None = None

    @model_validator(mode="before")
    @classmethod
    def normalize_vertical_length(cls, values: object) -> object:
        """Load the earlier single-step vertical geometry into explicit step fields."""
        if (
            isinstance(values, dict)
            and type(values.get("length")) is int
            and values["length"] == 0
        ):
            values = {**values, "length": 1, "stepLengthTenths": 0}
        return values

    def geometry(self) -> tuple[int, int, int, str, int, int, int]:
        """Identify the path independently of its display name or traversal time."""
        return (
            self.startX,
            self.startY,
            self.startZ,
            self.direction,
            self.length,
            self.stepLengthTenths,
            self.heightChangeTenths,
        )

    @field_validator("heightChangeTenths")
    @classmethod
    def require_height_change(cls, value: int) -> int:
        """Require an incline to gain or lose elevation."""
        if value == 0:
            raise ValueError("Height change per step cannot be zero.")
        return value

    @property
    def endXTenths(self) -> int:
        """Return the authored end X in exact tenths."""
        return (
            10 * self.startX
            + CARDINAL_VECTORS[self.direction][0] * self.length * self.stepLengthTenths
        )

    @property
    def endYTenths(self) -> int:
        """Return the authored end Y in exact tenths."""
        return (
            10 * self.startY
            + CARDINAL_VECTORS[self.direction][1] * self.length * self.stepLengthTenths
        )

    @property
    def endX(self) -> int:
        """Return the end point's x coordinate in authoring order."""
        return self.endXTenths // 10

    @property
    def endY(self) -> int:
        """Return the end point's y coordinate in authoring order."""
        return self.endYTenths // 10

    @property
    def end_tenths(self) -> int:
        """Return the exact elevation of the end point in authoring order."""
        return 10 * self.startZ + self.travelSteps * self.heightChangeTenths

    @property
    def travelSteps(self) -> int:
        """Return the number of climb steps, including a vertical segment."""
        return self.length

    @property
    def endZ(self) -> int | None:
        """Return the end point's whole elevation if it has one."""
        return self.end_tenths // 10 if self.end_tenths % 10 == 0 else None

    @property
    def lowerX(self) -> int:
        """Return the lower endpoint's x coordinate."""
        return self.startX if self.heightChangeTenths > 0 else self.endX

    @property
    def lowerY(self) -> int:
        """Return the lower endpoint's y coordinate."""
        return self.startY if self.heightChangeTenths > 0 else self.endY

    @property
    def lowerZ(self) -> int:
        """Return the lower endpoint's integer world elevation."""
        return self.z_at(0)

    @property
    def vector(self) -> tuple[int, int]:
        """Return the uphill unit step."""
        if self.stepLengthTenths == 0:
            return (0, 0)
        return self.entry_vector

    @property
    def entry_vector(self) -> tuple[int, int]:
        """Return the facing that selects the uphill entrance."""
        dx, dy = CARDINAL_VECTORS[self.direction]
        return (dx, dy) if self.heightChangeTenths > 0 else (-dx, -dy)

    @property
    def upperX(self) -> int:
        """Return the upper endpoint's x coordinate."""
        return self.endX if self.heightChangeTenths > 0 else self.startX

    @property
    def upperY(self) -> int:
        """Return the upper endpoint's y coordinate."""
        return self.endY if self.heightChangeTenths > 0 else self.startY

    def tenths_at(self, progress: int) -> int:
        """Return the exact elevation in tenths after `progress` squares."""
        rise = abs(self.heightChangeTenths)
        lower_tenths = min(10 * self.startZ, self.end_tenths)
        return lower_tenths + progress * rise

    def z_at(self, progress: int) -> int:
        """Return the integer world elevation (floored) after `progress` squares."""
        return self.tenths_at(progress) // 10

    @property
    def upperZ(self) -> int | None:
        """Return the upper endpoint elevation, or None when it is fractional."""
        return self.endZ if self.heightChangeTenths > 0 else self.startZ

    def horizontal_tenths_at(self, progress: int) -> tuple[int, int]:
        """Return exact horizontal coordinates at one climb step."""
        dx, dy = self.entry_vector
        lower_x = 10 * self.startX if self.heightChangeTenths > 0 else self.endXTenths
        lower_y = 10 * self.startY if self.heightChangeTenths > 0 else self.endYTenths
        return (
            lower_x + dx * progress * self.stepLengthTenths,
            lower_y + dy * progress * self.stepLengthTenths,
        )

    def xy_at(self, progress: int) -> tuple[int, int]:
        """Return the integer occupied square for one exact climb step."""
        x, y = self.horizontal_tenths_at(progress)
        return x // 10, y // 10

    def progress_at(self, x: int, y: int, z: int | None = None) -> int | None:
        """Find a matching step, using elevation to disambiguate horizontal cells."""
        if (x, y, z) == (self.upperX, self.upperY, self.upperZ):
            return self.travelSteps
        for progress in range(self.travelSteps + 1):
            if self.xy_at(progress) == (x, y) and (
                z is None or self.z_at(progress) == z
            ):
                return progress
        return None

    def is_whole_step(self, progress: int) -> bool:
        """Return whether this step coincides with a whole platform square."""
        x, y = self.horizontal_tenths_at(progress)
        return x % 10 == 0 and y % 10 == 0 and self.tenths_at(progress) % 10 == 0

    def landing_boundaries(self) -> list[tuple[int, int, int, int, int]]:
        """Return each landing's unit wall edge directed into the incline."""
        dx, dy = self.vector
        if (dx, dy) == (0, 0):
            return []
        return [
            (x, y, x + edge_dx, y + edge_dy, self.z_at(progress))
            for progress, edge_dx, edge_dy in (
                (0, dx, dy),
                (self.travelSteps, -dx, -dy),
            )
            if self.is_whole_step(progress)
            for x, y in [self.xy_at(progress)]
        ]

    def allows_entry_at(self, progress: int) -> bool:
        """Allow boarding at the configured authored ends, or along an unrestricted flight."""
        if self.entryEnds == "both":
            return True
        if self.entryEnds == "none":
            return False
        from_lower = (self.entryEnds == "start") == (self.heightChangeTenths > 0)
        return progress == (0 if from_lower else self.travelSteps)

    def entries(self) -> tuple[tuple[int, int, int, int, int], ...]:
        """Return (x, y, z, dx, dy) for enabled endpoint entrances."""
        dx, dy = self.entry_vector
        entries = []
        if self.is_whole_step(0) and self.allows_entry_at(0):
            entries.append((self.lowerX, self.lowerY, self.lowerZ, dx, dy))
        if self.upperZ is not None and self.allows_entry_at(self.travelSteps):
            entries.append((self.upperX, self.upperY, self.upperZ, -dx, -dy))
        return tuple(entries)


class AmbianceType(BaseModel):
    """One server-discovered ambiance sound available to world editors."""

    id: str = Field(min_length=1, max_length=128)
    title: str = Field(min_length=1, max_length=100)
    url: str = Field(min_length=1)


class StructureUpsertPacket(BasePacket):
    """Broadcast a complete canonical structure after a live mutation."""

    type: Literal["structure_upsert"]
    structure: WallStructure


class StructureRemovePacket(BasePacket):
    """Broadcast removal of one canonical structure."""

    type: Literal["structure_remove"]
    structureId: str


class DoorActionsPacket(BasePacket):
    """Publish immediately applicable door choices for the receiving listener."""

    type: Literal["door_actions"] = "door_actions"
    targets: list[DoorTarget]


class DoorActionResultPacket(BasePacket):
    """Report an operation or an exclusive, transient keypad session."""

    type: Literal["door_action_result"]
    ok: bool
    action: Literal[
        "add",
        "update",
        "remove",
        "interact",
        "open",
        "close",
        "lock",
        "unlock",
        "keypad_begin",
        "keypad_digit",
        "keypad_submit",
        "keypad_cancel",
    ]
    message: str
    structureId: str
    doorId: str | None = None
    requestId: str | None = None
    keypadSessionId: str | None = None
    keypadActive: bool = False
    keypadAction: Literal["lock", "unlock"] | None = None
    keypadPolicy: PinPolicy | None = None
    keypadDeadlineMs: int | None = None


class StructureActionResultPacket(BasePacket):
    """Report a World Builder mutation result to its caller."""

    type: Literal["structure_action_result"]
    requestId: str | None = None
    ok: bool
    action: Literal["add", "resize", "slide", "rotate", "update", "delete"]
    message: str
    structureId: str | None = None


class AmbianceUpsertPacket(BasePacket):
    """Broadcast a complete canonical ambiance after a live mutation."""

    type: Literal["ambiance_upsert"]
    ambiance: AmbianceRegion


class AmbianceRemovePacket(BasePacket):
    """Broadcast removal of one canonical ambiance region."""

    type: Literal["ambiance_remove"]
    ambianceId: str


class AmbianceActionResultPacket(BasePacket):
    """Report one permission-gated ambiance mutation to its caller."""

    type: Literal["ambiance_action_result"]
    requestId: str | None = None
    ok: bool
    action: Literal["add", "update", "resize", "slide", "delete"]
    message: str
    ambianceId: str | None = None


class ItemActionResultPacket(BasePacket):
    type: Literal["item_action_result"]
    acceptedField: EditorValue | None = None
    ok: bool
    action: Literal[
        "add",
        "duplicate",
        "pickup",
        "drop",
        "delete",
        "transfer",
        "hand",
        "use",
        "secondary_use",
        "playback",
        "update",
    ]
    message: str
    itemId: str | None = None
    requestId: str | None = None


class ItemTransferTargetSummary(BaseModel):
    userId: str
    username: str
    online: bool


class ItemTransferTargetsResultPacket(BasePacket):
    type: Literal["item_transfer_targets"]
    itemId: str
    targets: list[ItemTransferTargetSummary]


class ItemHandTargetsResultPacket(BasePacket):
    """List online users who can currently receive the carried item."""

    type: Literal["item_hand_targets"]
    itemId: str
    targets: list[ItemTransferTargetSummary]


class ItemUseSoundPacket(BasePacket):
    type: Literal["item_use_sound"]
    itemId: str
    sound: str
    x: int
    y: int
    z: int
    acousticZoneId: str
    range: int | None = None


class WorldSoundPacket(BasePacket):
    """One server-validated positional sound emitted by world geometry."""

    type: Literal["world_sound"]
    sound: str
    x: int
    y: int
    z: int
    acousticZoneId: str
    range: int | None = None
    doorOrientation: Literal["horizontal", "vertical"] | None = None
    actorId: str | None = None
    localFeedback: bool = False
    gain: float = 1.0


class ItemClockAnnouncePacket(BasePacket):
    type: Literal["item_clock_announce"]
    itemId: str
    sounds: list[str]
    x: int
    y: int
    z: int
    acousticZoneId: str
    range: int | None = None


class ItemPianoNoteBroadcastPacket(BasePacket):
    type: Literal["item_piano_note"]
    itemId: str
    senderId: str
    keyId: str
    midi: int = Field(ge=0, le=127)
    on: bool
    instrument: str
    voiceMode: Literal["mono", "poly"]
    octave: int = Field(ge=-2, le=2)
    attack: int = Field(ge=0, le=100)
    decay: int = Field(ge=0, le=100)
    release: int = Field(ge=0, le=100)
    brightness: int = Field(ge=0, le=100)
    x: int
    y: int
    z: int
    emitRange: int = Field(ge=1)


class ItemPianoStatusPacket(BasePacket):
    type: Literal["item_piano_status"]
    itemId: str
    sessionId: str | None = None
    event: Literal[
        "controls",
        "use_mode_entered",
        "record_started",
        "record_paused",
        "record_resumed",
        "record_stopped",
        "playback_started",
        "playback_stopped",
    ]
    recordingState: Literal["idle", "recording", "paused", "playback"] | None = None
    controls: list[dict] = Field(default_factory=list)


class ElevatorPassengerPacket(BasePacket):
    """One passenger crossing announced only to cabin and landing listeners."""

    type: Literal["elevator_passenger"] = "elevator_passenger"
    itemId: str
    playerId: str
    event: Literal["entered", "left"]
    message: str


class ElevatorPositionPacket(BasePacket):
    """Publish a moving cabin's transient height without changing its saved landing."""

    type: Literal["elevator_position"] = "elevator_position"
    itemId: str
    z: int


class ItemElevatorStatusPacket(BasePacket):
    """Targeted elevator occupancy/travel state for one rider."""

    type: Literal["item_elevator_status"]
    itemId: str
    event: Literal["entered", "moving", "arrived", "exited"]
    z: int
    message: str | None = None


class AdminRoleDeleteAction(BaseModel):
    """Visible Delete row with an optional reason this role is protected."""

    label: str
    tooltip: str
    unavailableMessage: str | None = None


class AdminRoleMenuAction(BaseModel):
    """Label and help for one role-list action."""

    label: str
    tooltip: str


class AdminRoleNameField(AdminRoleMenuAction):
    """Role creation form label and grid-owned input limit."""

    fieldLabel: str
    maxLength: int = Field(gt=0)


class AdminRoleActions(BaseModel):
    """Shared add and replacement actions for role menus."""

    add: AdminRoleNameField
    replacement: AdminRoleMenuAction


class AdminRoleSummary(BaseModel):
    id: int
    name: str
    isSystem: bool
    userCount: int
    permissions: list[str]
    deleteAction: AdminRoleDeleteAction
    replacementRoles: list[str] = Field(default_factory=list)
    permissionEditDenial: str | None = None


class AdminRolesListResultPacket(BasePacket):
    type: Literal["admin_roles_list"]
    requestId: str | None = None
    roles: list[AdminRoleSummary]
    permissionKeys: list[str]
    permissionTooltips: dict[str, str] | None = None
    roleActions: AdminRoleActions


class AccountDeletionChoice(AdminRoleMenuAction):
    """An actionable choice for the named account."""

    id: Literal["no", "yes"]


class AccountDeletionConfirmation(BaseModel):
    """The confirmation offered for an eligible account."""

    title: str
    choices: list[AccountDeletionChoice]


class AdminUserSummary(BaseModel):
    id: str
    username: str
    role: str
    status: Literal["active", "disabled"]
    lastSeenAt: int
    online: bool = False
    label: str
    deleteConfirmation: AccountDeletionConfirmation | None = None


class AdminUsersListResultPacket(BasePacket):
    type: Literal["admin_users_list"]
    requestId: str | None = None
    users: list[AdminUserSummary]


class RolePermissionValue(BaseModel):
    """One canonical role permission acknowledged to its editor."""

    role: str
    permission: str
    enabled: bool


class AdminActionResultPacket(BasePacket):
    type: Literal["admin_action_result"]
    requestId: str | None = None
    ok: bool
    action: Literal[
        "role_create",
        "role_update_permissions",
        "role_delete",
        "user_list",
        "user_set_role",
        "user_ban",
        "user_unban",
        "user_delete",
    ]
    message: str
    permissionValue: RolePermissionValue | None = None


class RegionUpsertPacket(BasePacket):
    """Broadcast a complete canonical region after a live mutation."""

    type: Literal["region_upsert"]
    region: NamedRegion


class RegionRemovePacket(BasePacket):
    """Broadcast removal of one canonical named region."""

    type: Literal["region_remove"]
    regionId: str


class RegionActionResultPacket(BasePacket):
    """Report one permission-gated region mutation to its caller."""

    type: Literal["region_action_result"]
    requestId: str | None = None
    ok: bool
    action: Literal["add", "update", "resize", "slide", "delete"]
    message: str
    regionId: str | None = None


class TravelatorUpsertPacket(BasePacket):
    """Broadcast canonical travelator geometry after an edit."""

    type: Literal["travelator_upsert"]
    travelator: Travelator


class TravelatorRemovePacket(BasePacket):
    """Broadcast removal of a travelator."""

    type: Literal["travelator_remove"]
    travelatorId: str


class TravelatorAuthoringResultPacket(BasePacket):
    """Return the canonical draft and ordered server-projected editor rows."""

    type: Literal["travelator_authoring_result"]
    action: Literal["new", "inspect", "set", "create"]
    requestId: str
    ok: bool
    message: str = ""
    travelatorId: str | None = None
    draft: TravelatorDraft | None = None
    fields: list[BuilderField] | None = None
    revision: str | None = None


class InclineUpsertPacket(BasePacket):
    """Broadcast canonical incline geometry after an edit."""

    type: Literal["incline_upsert"]
    incline: Incline


class InclineRemovePacket(BasePacket):
    """Broadcast removal of an incline."""

    type: Literal["incline_remove"]
    inclineId: str


class InclineAuthoringResultPacket(BasePacket):
    """Return the canonical incline draft and ordered server-projected editor rows."""

    type: Literal["incline_authoring_result"]
    action: Literal["new", "inspect", "set", "create"]
    requestId: str
    ok: bool
    message: str = ""
    inclineId: str | None = None
    draft: InclineDraft | None = None
    fields: list[BuilderField] | None = None
    revision: str | None = None


class InclineActionResultPacket(BasePacket):
    """Report a permission-gated incline deletion to its caller."""

    type: Literal["incline_action_result"]
    ok: bool
    action: Literal["delete"]
    message: str
    requestId: str | None = None
    inclineId: str | None = None


class TravelatorActionResultPacket(BasePacket):
    """Report a permission-gated travelator mutation to its caller."""

    type: Literal["travelator_action_result"]
    ok: bool
    action: Literal["add", "update", "delete"]
    message: str
    requestId: str | None = None
    travelatorId: str | None = None


class CheckpointSummary(BaseModel):
    """Public immutable checkpoint metadata, excluding authored-world secrets."""

    id: str
    label: str
    createdAt: int
    createdBy: str
    counts: dict[str, int]
    displayLabel: str = ""
    tooltip: str = ""


class CheckpointChangeCounts(BaseModel):
    """Number of additions, removals, and modifications in one dataset."""

    added: int
    removed: int
    modified: int


class CheckpointPreview(BaseModel):
    """Validated comparison tied to the current durable authored-world state."""

    checkpoint: CheckpointSummary
    worldRevision: str
    changes: dict[str, CheckpointChangeCounts]
    warnings: list[str]
    summary: str = ""
    confirmationPrompt: str = ""


class CheckpointResultPacket(BasePacket):
    """Report a checkpoint operation without exposing checkpoint payloads."""

    type: Literal["checkpoint_result"]
    action: Literal["capture", "list", "preview", "restore"]
    requestId: str | None = None
    ok: bool
    message: str
    checkpoints: list[CheckpointSummary] | None = None
    page: int | None = None
    hasNext: bool | None = None
    preview: CheckpointPreview | None = None
    checkpointUi: CheckpointUi | None = None


class WorldRestoredPacket(BasePacket):
    """Replace the client's authored world following a successful restore."""

    type: Literal["world_restored"]
    items: Annotated[
        list[dict],
        BeforeValidator(
            lambda rows: entity_rows(lambda: WorldItem, rows),
            json_schema_input_type=list["WorldItem"],
        ),
    ]
    structures: Annotated[
        list[dict],
        BeforeValidator(
            lambda rows: entity_rows(lambda: WallStructure, rows),
            json_schema_input_type=list["WallStructure"],
        ),
    ]
    regions: Annotated[
        list[dict],
        BeforeValidator(
            lambda rows: entity_rows(lambda: NamedRegion, rows),
            json_schema_input_type=list["NamedRegion"],
        ),
    ]
    ambiances: Annotated[
        list[dict],
        BeforeValidator(
            lambda rows: entity_rows(lambda: AmbianceRegion, rows),
            json_schema_input_type=list["AmbianceRegion"],
        ),
    ]
    platforms: Annotated[
        list[dict],
        BeforeValidator(
            lambda rows: entity_rows(lambda: Platform, rows),
            json_schema_input_type=list["Platform"],
        ),
    ] = Field(default_factory=list)
    travelators: Annotated[
        list[dict],
        BeforeValidator(
            lambda rows: entity_rows(lambda: Travelator, rows),
            json_schema_input_type=list["Travelator"],
        ),
    ] = Field(default_factory=list)
    inclines: Annotated[
        list[dict],
        BeforeValidator(
            lambda rows: entity_rows(lambda: Incline, rows),
            json_schema_input_type=list["Incline"],
        ),
    ] = Field(default_factory=list)
    soundLibrary: list[PublicSound] = Field(default_factory=list)
