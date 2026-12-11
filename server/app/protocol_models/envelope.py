"""Validated builtin client request envelope; package requests register separately."""

from __future__ import annotations

from pydantic import TypeAdapter
from .audio import WorldSoundInterestPacket
from .library import SoundLibraryRequest
from .administration import (
    AdminRoleCreatePacket,
    AdminRoleDeletePacket,
    AdminRoleUpdatePermissionsPacket,
    AdminRolesListPacket,
    AdminUserBanPacket,
    AdminUserDeletePacket,
    AdminUserSetRolePacket,
    AdminUserUnbanPacket,
    AdminUsersListPacket,
)
from .spaces import ElevatorSelectStopPacket, ElevatorUsePacket
from .builder import (
    AmbianceAddPacket,
    AmbianceDeletePacket,
    AmbianceResizePacket,
    AmbianceSlidePacket,
    AmbianceUpdatePacket,
    BuilderAuthoringPacket,
    CheckpointActionPacket,
    DoorActionPacket,
    ElevatorAuthoringPacket,
    ElevatorDeletePacket,
    InclineAuthoringPacket,
    InclineDeletePacket,
    PlatformAddPacket,
    PlatformDeletePacket,
    PlatformNewPacket,
    PlatformUpdatePacket,
    RegionAddPacket,
    RegionDeletePacket,
    RegionResizePacket,
    RegionSlidePacket,
    RegionUpdatePacket,
    StructureAddWallPacket,
    StructureDeletePacket,
    StructureResizeWallPacket,
    StructureRotateWallPacket,
    StructureSlideWallPacket,
    StructureUpdateWallPacket,
    TravelatorAddPacket,
    TravelatorAuthoringPacket,
    TravelatorDeletePacket,
    TravelatorUpdatePacket,
)
from .chat import ChatSubmitPacket
from .commands import (
    CommandMenuRequestPacket,
    CommandTextRequestPacket,
    GridSettingsPacket,
)
from .context_actions import ContextActionPacket, ContextActionsRequest
from .effects import EffectEditorPacket
from .items import (
    ItemActionsPacket,
    ItemAddPacket,
    ItemDeletePacket,
    ItemDropPacket,
    ItemDuplicatePacket,
    ItemHandPacket,
    ItemHandTargetsPacket,
    ItemInteractionPacket,
    ItemPianoNotePacket,
    ItemPianoRecordingPacket,
    ItemPickupPacket,
    ItemNamedActionPacket,
    ItemPlaybackActionPacket,
    ItemSecondaryUsePacket,
    ItemSessionExitPacket,
    ItemTransferPacket,
    ItemTransferTargetsPacket,
    ItemUpdatePacket,
    ItemUsePacket,
)
from .player import (
    ClimbPacket,
    LocatePacket,
    MovePacket,
    PingPacket,
    TeleportToPacket,
    TurnPacket,
    UpdateNicknamePacket,
    WorldReadoutPacket,
)
from .session import (
    AuthLoginPacket,
    AuthLogoutPacket,
    AuthReconnectPacket,
    AuthRegisterPacket,
    AuthResumePacket,
    LiveKitTokenRequestPacket,
    WelcomeReadyPacket,
)

ClientPacket = (
    WorldSoundInterestPacket
    | SoundLibraryRequest
    | CommandMenuRequestPacket
    | CommandTextRequestPacket
    | GridSettingsPacket
    | ContextActionsRequest
    | ContextActionPacket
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
    | ItemNamedActionPacket
    | ItemPlaybackActionPacket
    | ElevatorUsePacket
    | ElevatorSelectStopPacket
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
    | ElevatorAuthoringPacket
    | ElevatorDeletePacket
    | CheckpointActionPacket
    | PlatformNewPacket
    | PlatformAddPacket
    | PlatformUpdatePacket
    | PlatformDeletePacket
)

CLIENT_PACKET_ADAPTER: TypeAdapter[ClientPacket] = TypeAdapter(ClientPacket)
