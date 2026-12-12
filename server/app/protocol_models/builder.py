"""Builder packet and data contracts."""

from __future__ import annotations

from pydantic import BaseModel, Field, FiniteFloat, StrictInt
from typing import Literal, cast
from ..door_policy import PIN_MAX_LENGTH
from .common import (
    BasePacket,
    BuilderField,
    CHECKPOINT_LABEL_MAX_LENGTH,
    CheckpointUi,
    DEFAULT_TRAVELATOR_SECONDS_PER_SQUARE,
    DEFAULT_TRAVEL_TIME_MS,
    DoorTarget,
    InclineDraft,
    PinPolicy,
    PlacementField,
    PlatformDraft,
    RelativePropertyOperation,
    TravelTimeMs,
    TravelatorDraft,
    TravelatorSecondsPerSquare,
    WorldCoordinate,
)
from .spaces import (
    AudioChannel,
    AmbianceRegion,
    Elevator,
    ElevatorTarget,
    Incline,
    NamedRegion,
    Platform,
    Travelator,
    WallStructure,
)
from .context_actions import ContextActionDescriptor, InteractionAction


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
    z: WorldCoordinate | None = None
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


class ChannelAddPacket(BasePacket):
    """Create one audio channel with a default unique name."""

    type: Literal["channel_add"]
    requestId: str | None = None


class ChannelUpdatePacket(BasePacket):
    """Set one editor field of an audio channel, bound to the revision seen."""

    type: Literal["channel_update"]
    requestId: str | None = None
    channelId: str = Field(min_length=1, max_length=128)
    field: str = Field(min_length=1, max_length=80)
    value: str | int | float | bool | None = None
    operation: RelativePropertyOperation | None = None
    expectedRevision: str | None = Field(default=None, min_length=1, max_length=128)


class ChannelDeletePacket(BasePacket):
    """Delete one audio channel."""

    type: Literal["channel_delete"]
    requestId: str | None = None
    channelId: str = Field(min_length=1, max_length=128)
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


class ElevatorAuthoringPacket(BasePacket):
    """Project or apply one elevator authoring field."""

    type: Literal["elevator_authoring"]
    action: Literal["new", "inspect", "set", "create"]
    requestId: str = Field(min_length=1, max_length=128)
    elevatorId: str | None = None
    draft: dict[str, object] | None = None
    field: str | None = None
    value: str | int | float | bool | None = None
    operation: RelativePropertyOperation | None = None
    expectedRevision: str | None = None


class ElevatorDeletePacket(BasePacket):
    """Delete an elevator that is parked and empty."""

    type: Literal["elevator_delete"]
    requestId: str | None = Field(default=None, max_length=128)
    elevatorId: str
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


CheckpointOperation = Literal["capture", "list", "preview", "restore"]


class CheckpointActionPacket(BasePacket):
    """Apply an opaque offered checkpoint action with an optional text value."""

    type: Literal["checkpoint_action"]
    requestId: str = Field(min_length=1, max_length=100)
    intent: InteractionAction
    value: str | None = Field(default=None, max_length=CHECKPOINT_LABEL_MAX_LENGTH)

    @property
    def operation(self) -> CheckpointOperation | None:
        """Recognize only the server's checkpoint interaction commands."""
        if self.intent.id not in {"capture", "list", "preview", "restore"}:
            return None
        return cast(CheckpointOperation, self.intent.id)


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
    elevators: list[ElevatorTarget] = Field(default_factory=list)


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


class ChannelUpsertPacket(BasePacket):
    """Broadcast a complete audio channel after a live edit."""

    type: Literal["channel_upsert"]
    channel: AudioChannel


class ChannelRemovePacket(BasePacket):
    """Broadcast removal of one audio channel."""

    type: Literal["channel_remove"]
    channelId: str


class ChannelActionResultPacket(BasePacket):
    """Report one permission-gated channel edit to its caller."""

    type: Literal["channel_action_result"]
    requestId: str | None = None
    ok: bool
    action: Literal["add", "update", "delete"]
    message: str
    channelId: str | None = None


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


class ElevatorUpsertPacket(BasePacket):
    """Broadcast an elevator's authored settings and current car state."""

    type: Literal["elevator_upsert"] = "elevator_upsert"
    elevator: Elevator


class ElevatorRemovePacket(BasePacket):
    """Broadcast removal of an elevator."""

    type: Literal["elevator_remove"] = "elevator_remove"
    elevatorId: str


class ElevatorAuthoringResultPacket(BasePacket):
    """Return the elevator draft and ordered server-projected editor rows."""

    type: Literal["elevator_authoring_result"] = "elevator_authoring_result"
    action: Literal["new", "inspect", "set", "create"]
    requestId: str
    ok: bool
    message: str = ""
    elevatorId: str | None = None
    draft: dict[str, object] | None = None
    fields: list[BuilderField] | None = None
    revision: str | None = None


class ElevatorActionResultPacket(BasePacket):
    """Report a permission-gated elevator deletion to its caller."""

    type: Literal["elevator_action_result"] = "elevator_action_result"
    ok: bool
    action: Literal["delete"]
    message: str
    requestId: str | None = None
    elevatorId: str | None = None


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
    previewAction: ContextActionDescriptor | None = None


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
    restoreAction: ContextActionDescriptor | None = None


class CheckpointResultPacket(BasePacket):
    """Report a checkpoint operation without exposing checkpoint payloads."""

    type: Literal["checkpoint_result"]
    action: CheckpointOperation
    requestId: str | None = None
    ok: bool
    message: str
    checkpoints: list[CheckpointSummary] | None = None
    page: int | None = None
    hasNext: bool | None = None
    preview: CheckpointPreview | None = None
    checkpointUi: CheckpointUi | None = None
