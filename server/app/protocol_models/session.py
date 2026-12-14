"""Session packet and data contracts."""

from __future__ import annotations

from typing import Annotated, Literal
from pydantic import BaseModel, BeforeValidator, Field
from ..wire_validation import entity_rows
from ..wire_metadata import ItemTemplateImport
from .common import (
    AuthPolicy,
    BasePacket,
    BuilderField,
    CheckpointUi,
    CommandAccess,
    DoorTarget,
    FacingDeg,
    LIVEKIT_UNAVAILABLE_MESSAGE,
    PublicSound,
    ServerInfo,
    SessionAuth,
    UiDefinitions,
    WorldConfig,
)
from .context_actions import ContextActionDescriptor
from .items import WorldItem
from .spaces import (
    AudioChannel,
    Elevator,
    ElevatorTarget,
    AmbianceRegion,
    Incline,
    NamedRegion,
    Platform,
    Travelator,
    WallStructure,
)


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
    elevatorActions: list[ElevatorTarget] | None = None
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
    channels: (
        Annotated[
            list[dict],
            BeforeValidator(
                lambda rows: entity_rows(lambda: AudioChannel, rows),
                json_schema_input_type=list["AudioChannel"],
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
    elevators: (
        Annotated[
            list[dict],
            BeforeValidator(
                lambda rows: entity_rows(lambda: Elevator, rows),
                json_schema_input_type=list["Elevator"],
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
    # The published web app build, and the oldest build this grid accepts.
    clientVersion: str | None = None
    minClientVersion: str | None = None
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
    adminMenuActions: list[ContextActionDescriptor] | None = None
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
    itemTemplateImport: ItemTemplateImport | None = None
    builderMenu: list[BuilderField] | None = None
    checkpointUi: CheckpointUi | None = None
    adminMenuActions: list[ContextActionDescriptor] | None = None


class UserLeftPacket(BasePacket):
    type: Literal["user_left"]
    id: str


class LiveKitTokenPacket(BasePacket):
    """Short-lived LiveKit credentials for one authenticated browser session."""

    type: Literal["livekit_token"]
    token: str
    url: str


class LiveKitUnavailablePacket(BasePacket):
    """Tell an authenticated client that this grid has no voice service configured."""

    type: Literal["livekit_unavailable"] = "livekit_unavailable"
    message: str = LIVEKIT_UNAVAILABLE_MESSAGE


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
    channels: Annotated[
        list[dict],
        BeforeValidator(
            lambda rows: entity_rows(lambda: AudioChannel, rows),
            json_schema_input_type=list["AudioChannel"],
        ),
    ] = Field(default_factory=list)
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
    elevators: Annotated[
        list[dict],
        BeforeValidator(
            lambda rows: entity_rows(lambda: Elevator, rows),
            json_schema_input_type=list["Elevator"],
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
