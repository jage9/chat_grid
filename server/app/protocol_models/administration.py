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
]


class AdminRequest(BasePacket):
    """Correlate an administration reply with the control that submitted it."""

    requestId: str | None = None


class AdminInteractionPacket(AdminRequest):
    """Apply one server-offered administration interaction."""

    type: Literal["admin_interaction"]
    requestId: str = Field(min_length=1, max_length=128)
    action: InteractionAction


class AdminRolesListPacket(AdminRequest):
    type: Literal["admin_roles_list"]
    userId: str | None = None


class AdminRoleCreatePacket(AdminRequest):
    type: Literal["admin_role_create"]
    name: str = Field(min_length=ROLE_NAME_MIN_LENGTH, max_length=ROLE_NAME_MAX_LENGTH)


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
    minLength: int = Field(ge=0)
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


class AdminActionResultPacket(BasePacket):
    type: Literal["admin_action_result"]
    requestId: str | None = None
    ok: bool
    action: AdminActionName
    message: str
    permissionValue: RolePermissionValue | None = None
