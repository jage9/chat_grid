"""Items packet and data contracts."""

from __future__ import annotations

from typing import Annotated, Literal
from pydantic import BaseModel, ConfigDict, Field, StrictInt
from .audio import ItemSoundPlayback
from .context_actions import (
    ContextActionExecutor,
    InteractionAction,
)
from .common import (
    BasePacket,
    EditorValue,
    InspectValue,
    ItemEditorValue,
    Offset,
    RelativePropertyOperation,
    WorldCoordinate,
)


# Quantities stay within the integers JSON and browsers represent exactly.
MAX_QUANTITY = 2**53 - 1
# An item template's UTF-8 size limit. A request may carry one character more,
# so text cut off at the field's length still reaches the grid as too large.
MAX_TEMPLATE_BYTES = 65_536
MAX_TEMPLATE_TEXT = MAX_TEMPLATE_BYTES + 1


class ItemAddPacket(BasePacket):
    type: Literal["item_add"]
    itemType: str = Field(min_length=1)
    preset: str | None = Field(default=None, max_length=64)


class ItemTemplatePacket(BasePacket):
    """Export an item as template text, or check or place template text here."""

    type: Literal["item_template"]
    requestId: str = Field(min_length=1, max_length=128)
    action: Literal["export", "preview", "import"]
    itemId: str | None = Field(default=None, max_length=80)
    text: str | None = Field(default=None, max_length=MAX_TEMPLATE_TEXT)
    # An import confirms one preview by returning that preview's token.
    previewToken: str | None = Field(default=None, max_length=64)


class ItemTemplateResultPacket(BasePacket):
    """Correlated template text, preview, placement or refusal."""

    type: Literal["item_template_result"] = "item_template_result"
    requestId: str
    action: Literal["export", "preview", "import"]
    ok: bool
    message: str
    # Exported template text.
    text: str | None = None
    # The placed item.
    itemId: str | None = None
    # Identifies what a preview described, for the import that confirms it.
    previewToken: str | None = None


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
    management: bool = False
    executor: ContextActionExecutor
    expectedRevision: int | None = None


class ItemActionsResultPacket(BasePacket):
    """Correlated action projection for each requested item."""

    type: Literal["item_actions_result"] = "item_actions_result"
    requestId: str
    items: dict[str, list[ItemActionDescriptor]]
    itemOrder: list[str] = Field(default_factory=list)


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
    # How many units of a stack to drop; the grid asks when a stack omits it.
    quantity: int | None = Field(default=None, ge=1, le=MAX_QUANTITY)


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
    # How many units of a stack to hand; the grid asks when a stack omits it.
    quantity: int | None = Field(default=None, ge=1, le=MAX_QUANTITY)


class ItemHandTargetsPacket(BasePacket):
    """Request currently eligible recipients for a carried item."""

    type: Literal["item_hand_targets"]
    itemId: str


class ItemUsePacket(BasePacket):
    type: Literal["item_use"]
    itemId: str


class ItemInteractionSound(BaseModel):
    """Sound chooser settings for a row that picks a library sound."""

    purpose: Literal["one-shot", "continuous"] = "one-shot"
    value: str = Field(default="", max_length=2048)


class ItemInteractionInsert(BaseModel):
    """Text a text view offers to insert at the cursor, such as a variable."""

    label: str
    value: str = Field(min_length=1, max_length=64)
    tooltip: str = ""


class ItemInteractionOption(BaseModel):
    """One choice of a list field, with help for choosing it."""

    id: str
    label: str
    tooltip: str = ""


class ItemInteractionRange(BaseModel):
    """Bounds and step a numeric field row's help reads."""

    min: float
    max: float
    step: float | None = None


class ItemInteractionField(BaseModel):
    """What the shared property help reads for an adjustable row."""

    valueType: str
    value: str = ""
    range: ItemInteractionRange | None = None
    options: list[ItemInteractionOption] = Field(default_factory=list)


class ItemInteractionMenuEntry(BaseModel):
    """One entry of a list row's actions menu."""

    id: str
    label: str
    tooltip: str
    action: InteractionAction


class ItemInteractionRow(BaseModel):
    """Accessible row or shortcut in a server-authored interaction."""

    id: str
    label: str
    tooltip: str
    action: InteractionAction
    shortcut: str = ""
    # Left/Right and Page keys send this with the operation as the value.
    adjust: InteractionAction | None = None
    # Enter opens the shared sound chooser; the choice is sent with `action`.
    sound: ItemInteractionSound | None = None
    # Type, range and options for the shared Space help of a field row.
    field: ItemInteractionField | None = None
    # The selected entry's actions menu (context menu keys). Alt+Up and Alt+Down
    # send the entries with ids "up" and "down".
    menu: list[ItemInteractionMenuEntry] = Field(default_factory=list)


ItemSessionKind = Annotated[str, Field(min_length=1, max_length=96, pattern=r"\S")]


class ItemInteractionView(BaseModel):
    """Common list, text entry and default-No confirmation presentation."""

    id: str
    kind: Literal["list", "text", "confirm"]
    title: str
    message: str = ""
    # Row id the list cursor starts on the first time this view opens.
    focus: str = ""
    rows: list[ItemInteractionRow] = Field(default_factory=list)
    commands: list[ItemInteractionRow] = Field(default_factory=list)
    back: InteractionAction | None = None
    refresh: InteractionAction | None = None
    submit: InteractionAction | None = None
    value: str = ""
    maxLength: int = Field(default=1000, ge=1, le=10000)
    submitLabel: str = "Save"
    label: str = "Text"
    # Offered from the text field's command menu and inserted at the cursor.
    inserts: list[ItemInteractionInsert] = Field(default_factory=list, max_length=64)
    requiresProximity: bool = Field(default=True, exclude=True)
    sessionKind: ItemSessionKind = Field(default="interaction", exclude=True)


class ItemInteractionPacket(BasePacket):
    """Return an opaque action selected from a plugin-authored view."""

    type: Literal["item_interaction"]
    itemId: str
    sessionId: str | None = None
    requestId: str = Field(min_length=1, max_length=128)
    action: InteractionAction
    value: str | None = Field(default=None, max_length=10000)


class ItemInteractionResultPacket(BasePacket):
    """Correlated interaction feedback and the next accessible view."""

    type: Literal["item_interaction_result"]
    itemId: str
    requestId: str | None = None
    ok: bool
    message: str = ""
    recordMessage: bool | None = None
    view: ItemInteractionView | None = None
    close: bool = False
    sessionId: str | None = None
    sessionKind: ItemSessionKind = "interaction"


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
    kind: ItemSessionKind
    reason: str = ""


class ItemPlaybackActionPacket(BasePacket):
    """Request one action on the current shared playback selection."""

    type: Literal["item_playback_action"]
    itemId: str = Field(max_length=80)
    action: Literal["next", "previous", "repeat", "shuffle", "random"]
    expectedRevision: StrictInt = Field(ge=1)


class ItemNamedActionPacket(BasePacket):
    """Choose one named action a rule offers on an item, by its rule's id."""

    type: Literal["item_named_action"]
    itemId: str = Field(max_length=80)
    ruleId: str = Field(max_length=80)
    expectedRevision: StrictInt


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


class ItemProtection(BaseModel):
    """Locks on an issued item and the account that manages them (see item_protection)."""

    authorityId: str
    authorityName: str
    edit: bool = False
    duplicate: bool = False
    handDrop: bool = False
    transfer: bool = False


class ItemCopyAuthority(BaseModel):
    """An issuer's source authority scoped to one current copied subtree."""

    rootId: str = Field(min_length=1)
    authorId: str = Field(min_length=1)


ItemCopyMode = Literal["default", "linked", "independent"]


class WorldItem(BaseModel):
    """One live item with effective authored values and server-only instance state."""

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
    # Server-only location: contained items never enter the physical world projection.
    parentItemId: str | None = Field(default=None, min_length=1, exclude=True)
    # Server-only issuance stock; None means unlimited, zero means exhausted.
    stock: StrictInt | None = Field(default=None, ge=0, exclude=True)
    # Server-only rule variables and memory; saved with the world, never sent.
    ruleState: dict = Field(default_factory=dict, exclude=True)
    # Server-only: shown through editor and inspect rows, never sent raw.
    protection: ItemProtection | None = Field(default=None, exclude=True)
    # Server-only: the item a Create item rule copied this one from.
    sourceId: str | None = Field(default=None, exclude=True)
    copyAuthority: ItemCopyAuthority | None = Field(default=None, exclude=True)
    definitionId: str | None = Field(default=None, exclude=True)
    definitionRevision: int = Field(default=0, exclude=True)
    definitionRefs: dict[str, str] = Field(default_factory=dict, exclude=True)
    copyMode: ItemCopyMode = Field(default="default", exclude=True)
    # Units in this stack (see item_stacks); 1 for an ordinary item.
    quantity: int = Field(default=1, ge=1, le=MAX_QUANTITY)
    stackable: bool = Field(default=False, exclude=True)
    display: dict[str, str] | None = None
    editorFields: list[ItemEditorValue] | None = None
    inspectFields: list[InspectValue] | None = None
    pianoPitchMap: list[Annotated[int, Field(ge=0, le=127)]] | None = Field(
        default=None, min_length=128, max_length=128
    )
    occupiedOffsets: list[Offset] = Field(default_factory=lambda: [{"x": 0, "y": 0}])


class PersistedWorldItem(BaseModel):
    """The decoded item record after resolving its optional authored definition."""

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
    # The account holding the item, saved in place of its live carrier.
    holderId: str | None = None
    parentItemId: str | None = Field(default=None, min_length=1)
    stock: StrictInt | None = Field(default=None, ge=0)
    ruleState: dict | None = None
    protection: ItemProtection | None = None
    sourceId: str | None = None
    copyAuthority: ItemCopyAuthority | None = None
    definitionId: str | None = Field(default=None, min_length=1)
    definitionRefs: dict[str, str] | None = None
    copyMode: ItemCopyMode | None = None
    # Saved only for stacks, so ordinary items keep their saved shape.
    quantity: int | None = Field(default=None, ge=1, le=MAX_QUANTITY)
    stackable: bool | None = None


class ItemUpsertPacket(BasePacket):
    type: Literal["item_upsert"]
    item: WorldItem


class ItemRemovePacket(BasePacket):
    type: Literal["item_remove"]
    itemId: str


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
        "named_action",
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
