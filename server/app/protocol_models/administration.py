"""Administration packet and data contracts."""

from __future__ import annotations

from pydantic import BaseModel, Field
from typing import Literal, TypeAlias
from ..names import ROLE_NAME_MAX_LENGTH, ROLE_NAME_MIN_LENGTH
from .common import BasePacket
from .context_actions import (
    ContextActionDescriptor,
    ContextActionExecutor,
    InteractionAction,
)


AdminActionName: TypeAlias = Literal[
    "role_create",
    "role_update_permissions",
    "role_delete",
    "user_list",
    "user_set_role",
    "user_ban",
    "user_unban",
    "user_delete",
    "item_recover",
]


class AdminRequest(BasePacket):
    """Correlate an administration reply with the control that submitted it."""

    requestId: str | None = None


class AdminInteractionPacket(AdminRequest):
    """Apply one server-offered administration interaction."""

    type: Literal["admin_interaction"]
    requestId: str = Field(min_length=1, max_length=128)
    action: InteractionAction
    value: str | None = None


class AdminRolesListPacket(AdminRequest):
    type: Literal["admin_roles_list"]
    userId: str | None = None


class AdminRoleCreatePacket(BaseModel):
    """Internal validated adapter for an offered role creation intent."""

    requestId: str | None = None
    name: str = Field(min_length=ROLE_NAME_MIN_LENGTH, max_length=ROLE_NAME_MAX_LENGTH)


class AdminRoleUpdatePermissionsPacket(BaseModel):
    """Internal validated adapter for an offered permission toggle."""

    requestId: str | None = None
    roleId: int = Field(gt=0, strict=True)
    permission: str = Field(min_length=1)
    expectedEnabled: bool


class AdminRoleDeletePacket(BaseModel):
    """Internal validated adapter for an offered role replacement choice."""

    requestId: str | None = None
    roleId: int = Field(gt=0, strict=True)
    replacementRoleId: int = Field(gt=0, strict=True)


class AdminUsersListPacket(AdminRequest):
    type: Literal["admin_users_list"]
    action: Literal["set_role", "ban", "unban", "delete_account"] | None = None


class AdminUserSetRolePacket(BaseModel):
    """Internal adapter for the already validated role assignment action."""

    requestId: str | None = None
    userId: str = Field(min_length=1, max_length=128)
    roleId: int = Field(gt=0, strict=True)


class AdminUserBanPacket(BaseModel):
    """Internal adapter for a currently authorized ban action."""

    requestId: str | None = None
    userId: str = Field(min_length=1, max_length=128)


class AdminUserUnbanPacket(BaseModel):
    """Internal adapter for a currently authorized unban action."""

    requestId: str | None = None
    userId: str = Field(min_length=1, max_length=128)


class AdminUserDeletePacket(BaseModel):
    """Internal adapter for a confirmed account deletion action."""

    requestId: str | None = None
    userId: str = Field(min_length=1, max_length=128)


class AdminRoleEditorAction(ContextActionDescriptor):
    """Role editor choice with the current permission value when applicable."""

    enabled: bool | None = None


class AdminRoleNameField(ContextActionDescriptor):
    """Role creation form label and grid-owned input limit."""

    fieldLabel: str
    minLength: int = Field(ge=0)
    maxLength: int = Field(gt=0)


class AdminRoleActions(BaseModel):
    """Currently available role-level actions."""

    add: AdminRoleNameField | None = None


class AdminRoleSummary(BaseModel):
    id: int
    name: str
    isSystem: bool
    userCount: int
    permissions: list[str]
    editorActions: list[AdminRoleEditorAction] = Field(default_factory=list)
    replacementActions: list[ContextActionDescriptor] = Field(default_factory=list)
    executor: ContextActionExecutor | None = None


class AdminRolesListResultPacket(BasePacket):
    type: Literal["admin_roles_list"]
    requestId: str | None = None
    roles: list[AdminRoleSummary]
    permissionKeys: list[str]
    permissionTooltips: dict[str, str] | None = None
    roleActions: AdminRoleActions
    userId: str | None = None


class AccountDeletionChoice(ContextActionDescriptor):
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
    executor: ContextActionExecutor | None = None


class AdminUsersListResultPacket(BasePacket):
    type: Literal["admin_users_list"]
    requestId: str | None = None
    users: list[AdminUserSummary]
    operation: Literal["set_role", "ban", "unban", "delete_account"] | None = None


class RolePermissionValue(BaseModel):
    """One canonical role permission acknowledged to its editor."""

    role: str
    permission: str
    enabled: bool
    editorAction: AdminRoleEditorAction | None = None


class AdminChoiceMenu(BaseModel):
    """A grid-authored list of choices opened from the Administration menu."""

    title: str
    choices: list[ContextActionDescriptor] = Field(min_length=1)


class AdminActionResultPacket(BasePacket):
    type: Literal["admin_action_result"]
    requestId: str | None = None
    ok: bool
    action: AdminActionName
    message: str
    permissionValue: RolePermissionValue | None = None
    menu: AdminChoiceMenu | None = None
