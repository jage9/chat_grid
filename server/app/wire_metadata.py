"""Validated dictionary contracts for projected controls and public session metadata.

Typed dictionaries preserve callers' ordinary mapping access. Additional metadata
is retained so a new optional control does not discard another client's fields.
"""

from typing import Annotated, Literal, Any
from typing_extensions import NotRequired, TypedDict
from pydantic import ConfigDict, Field, with_config
from .sound_sources import SoundKind

PositiveInt = Annotated[int, Field(gt=0)]
Scalar = str | int | float | bool


@with_config(ConfigDict(extra="allow"))
class Metadata(TypedDict):
    """Extensible metadata retains unknown optional properties on serialization."""


class Action(Metadata):
    """An ordered, labelled action or entity choice."""

    id: str
    label: str
    tooltip: NotRequired[str]


class ClientExecutor(TypedDict):
    kind: Literal["client"]
    adapter: str
    data: NotRequired[dict[str, str]]


class InteractionAction(Metadata):
    id: str
    data: NotRequired[dict[str, str]]


class InteractionExecutor(TypedDict):
    kind: Literal["interaction"]
    action: InteractionAction
    restoreMenuOnCancel: NotRequired[bool]
    pendingMessage: NotRequired[str]


class ContextMenuAction(Metadata):
    id: str
    label: str
    tooltip: str
    executor: ClientExecutor | InteractionExecutor


class MenuAction(Action):
    """A command palette entry with its display grouping and shortcut."""

    shortcut: str
    section: str


class NumericRange(Metadata):
    """Accepted numeric bounds, with optional adjustment cadence."""

    min: float
    max: float
    step: NotRequired[float]
    anchor: NotRequired[float]


class PinPolicy(Metadata):
    """Private keypad limits and prompts, never the secret itself."""

    minLength: PositiveInt
    maxLength: PositiveInt
    label: str
    entryPrompt: str
    setupPrompt: str
    confirmationPrompt: str
    mismatchMessage: str
    invalidMessage: str
    idleTimeoutMs: PositiveInt


class BuilderField(Metadata):
    """One server-owned field consumed by shared property controls."""

    id: Annotated[str, Field(min_length=1)]
    label: Annotated[str, Field(min_length=1)]
    tooltip: str
    valueType: NotRequired[str]
    value: NotRequired[Scalar]
    displayValue: NotRequired[str]
    range: NotRequired[NumericRange]
    options: NotRequired[list[Action]]
    maxLength: NotRequired[PositiveInt]
    minLength: NotRequired[Annotated[int, Field(ge=0)]]
    pinPolicy: NotRequired[PinPolicy]
    default: NotRequired[Scalar]
    context: NotRequired[Literal["list", "draft", "existing"]]
    section: NotRequired[str]
    confirmation: NotRequired[str]
    executor: NotRequired[ClientExecutor | InteractionExecutor]


class PlacementField(Metadata):
    """The offered placement choices, the selected choice and its readable value."""

    id: str
    label: str
    tooltip: str
    value: str
    displayValue: str


class CheckpointLabel(Metadata):
    """Checkpoint names have an explicit input length limit."""

    id: str
    label: str
    tooltip: str
    maxLength: PositiveInt


class CheckpointUi(Metadata):
    """Ordered checkpoint pages and their local text entry contract."""

    pages: dict[str, list["CheckpointMenuAction"]]
    titles: dict[str, str]
    labelField: CheckpointLabel


class CheckpointMenuAction(ContextMenuAction):
    """Checkpoint row presentation and live capability contract."""

    presentation: NotRequired[Literal["input", "readout", "confirm", "empty"]]
    capability: NotRequired[Literal["capture", "view", "restore"]]


class AuthPolicy(Metadata):
    """Authentication text limits published before and after admission."""

    usernameMinLength: PositiveInt
    usernameMaxLength: PositiveInt
    passwordMinLength: PositiveInt
    passwordMaxLength: PositiveInt


class DoorTarget(Metadata):
    """One currently offered door operation target."""

    structureId: str
    doorId: str
    revision: int
    direction: str
    label: str
    discoveryLabel: str
    secondaryLabel: NotRequired[str]


class Position(Metadata):
    """A complete integer world position."""

    x: int
    y: int
    z: int


class Offset(Metadata):
    """One occupied cell offset from an item's anchor."""

    x: int
    y: int


class EditorValue(Metadata):
    """Accepted scalar editor value, optionally with a canonical display."""

    id: str
    value: Scalar
    displayValue: NotRequired[str]


class ItemEditorValue(Metadata):
    """Unknown optional controls can carry structured values for other clients."""

    id: str
    value: Any
    displayValue: NotRequired[str]
    # Controls for a field the item type does not define, such as a rule variable.
    metadata: NotRequired[dict[str, Any]]


class InspectValue(Metadata):
    """A server formatted inspection field."""

    id: str
    displayValue: str


class ElevatorControls(Metadata):
    """Current cabin choices published to a rider."""

    title: str
    autoOpen: bool
    options: list[Action]


class RectangleDraft(Metadata):
    """Shared geometry of a named rectangular world draft."""

    name: Annotated[str, Field(min_length=1)]
    startX: int
    startY: int
    endX: int
    endY: int


class PlatformDraft(RectangleDraft):
    """A platform before its identifier is allocated."""

    z: int
    footstepSet: NotRequired[Annotated[str, Field(min_length=1)]]
    teleportable: NotRequired[bool]
    travelTimeMs: NotRequired[Annotated[int, Field(ge=100, le=1000)]]


class TravelatorDraft(RectangleDraft):
    """A conveyor draft prior to geometry validation and creation."""

    floorZ: int
    secondsPerSquare: NotRequired[Annotated[float, Field(gt=0)]]


class InclineDraft(Metadata):
    """A complete slope draft; topology eligibility is checked when applied."""

    name: Annotated[str, Field(min_length=1)]
    startX: int
    startY: int
    startZ: int
    direction: Literal["north", "east", "south", "west"]
    length: Annotated[int, Field(ge=0, le=1000)]
    heightChangeTenths: Annotated[int, Field(ge=-1000, le=1000)]
    stepLengthTenths: NotRequired[Annotated[int, Field(ge=0, le=100)]]
    entryEnds: NotRequired[Literal["both", "start", "end", "none"]]
    travelTimeMs: NotRequired[Annotated[int, Field(ge=100, le=1000)]]


class Floor(Metadata):
    """Public elevation name in the world snapshot."""

    id: Annotated[str, Field(min_length=1)]
    name: Annotated[str, Field(min_length=1)]
    z: int


class WorldConfig(Metadata):
    """Required world admission configuration, extensible by optional policies."""

    gridSize: PositiveInt
    floors: list[Floor]
    hearingRadius: NotRequired[Annotated[float, Field(gt=0)]]
    movementTickMs: NotRequired[PositiveInt]
    movementMaxStepsPerTick: NotRequired[PositiveInt]


class ServerInfo(Metadata):
    """Instance identity and the optional public grid branding."""

    instanceId: str
    capabilities: NotRequired[list[str]]
    serverVersion: NotRequired[str]
    clientVersion: NotRequired[str]
    minClientVersion: NotRequired[str]
    expectedClientRevision: NotRequired[str]
    gridName: NotRequired[str]
    welcomeMessage: NotRequired[str]
    motd: NotRequired[str]


class SessionAuth(Metadata):
    """Effective session identity; raw role grants are not published here."""

    authenticated: bool
    userId: NotRequired[str | None]
    username: NotRequired[str | None]
    role: NotRequired[str | None]
    voiceSendAllowed: NotRequired[bool]
    adminMenuActions: NotRequired[list[ContextMenuAction]]
    policy: NotRequired[AuthPolicy]


class ItemTypeMetadata(Metadata):
    """The minimum public interface of a discovered item package."""

    type: Annotated[str, Field(min_length=1)]
    editableProperties: list[str]
    label: NotRequired[str]
    tooltip: NotRequired[str]
    capabilities: NotRequired[list[str]]


class ItemPresetMetadata(Metadata):
    """A ready-made item in the add-item list, built from a base type."""

    id: str
    label: str
    tooltip: str
    type: str


class ItemTemplateImport(Metadata):
    """The text entry offered after the built-in presets."""

    label: Annotated[str, Field(min_length=1)]
    tooltip: str
    maxLength: PositiveInt


class UiDefinitions(Metadata):
    """Current public item catalogue and optional server-owned interface metadata."""

    itemTypeOrder: list[Annotated[str, Field(min_length=1)]]
    itemTypes: list[ItemTypeMetadata]
    itemPresets: NotRequired[list[ItemPresetMetadata]]
    itemTemplateImport: NotRequired[ItemTemplateImport]
    facingLabels: NotRequired[dict[str, str]]
    commandAccess: NotRequired[dict[str, Literal[True] | str]]
    builderCatalog: NotRequired[dict[str, list[BuilderField]]]
    checkpointUi: NotRequired[CheckpointUi]


class EffectContext(Action):
    """One chain operation offered from a selected effect control."""

    page: NotRequired[str]
    action: NotRequired[str]


class EffectRow(Metadata):
    """Ordered-list action, adjustable numeric control or typed text field."""

    id: str
    label: str
    tooltip: str
    contextActions: NotRequired[list[EffectContext]]
    valueType: NotRequired[Literal["number", "text"]]
    displayValue: NotRequired[str]
    name: NotRequired[str]
    value: NotRequired[float | str]
    maxLength: NotRequired[int]
    edit: NotRequired[str]
    range: NotRequired[NumericRange]
    left: NotRequired[str]
    right: NotRequired[str]
    pageUp: NotRequired[str]
    pageDown: NotRequired[str]


class PublicSoundEntry(Metadata):
    """A resolved playlist entry published to the playback device."""

    url: str
    title: str
    kind: Literal["recording", "stream"]
    duration: NotRequired[Annotated[float, Field(gt=0)] | None]
    gain: NotRequired[float]


class PublicSound(Metadata):
    """A sound's public projection, excluding private upload storage details."""

    id: str
    name: str
    source: Literal["builtin", "link", "upload", "playlist"]
    eligibleCount: NotRequired[int]
    kind: SoundKind
    url: NotRequired[str | None]
    sourceUrl: NotRequired[str | None]
    entries: NotRequired[list[PublicSoundEntry] | None]
    warning: NotRequired[str | None]
    canEdit: NotRequired[bool]
    canRemove: NotRequired[bool]
    useCount: NotRequired[Annotated[int, Field(ge=0)]]
