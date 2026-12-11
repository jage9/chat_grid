"""Server-owned UI metadata for menus and server-backed command surfaces."""

from __future__ import annotations

from typing import TypedDict

from .protocol_models.administration import (
    AccountDeletionChoice,
    AccountDeletionConfirmation,
    AdminRoleActions,
    AdminRoleMenuAction,
    AdminRoleNameField,
)
from .protocol_models.context_actions import (
    ClientActionExecutor,
    ContextActionDescriptor,
    ContextActionExecutor,
    InteractionAction,
    InteractionActionExecutor,
)
from .names import ROLE_NAME_MAX_LENGTH, ROLE_NAME_MIN_LENGTH


class AdminMenuActionDefinition(TypedDict):
    """Server-authored metadata for one admin root action."""

    id: str
    label: str
    tooltip: str
    permission: str


class ItemManagementActionDefinition(TypedDict):
    """Server-authored metadata for one item-management action."""

    id: str
    label: str
    tooltip: str
    anyPermission: str
    ownPermission: str


ADMIN_ROLE_ACTIONS = AdminRoleActions(
    add=AdminRoleNameField(
        label="Add role",
        tooltip="Create a new role.",
        fieldLabel="Role name",
        minLength=ROLE_NAME_MIN_LENGTH,
        maxLength=ROLE_NAME_MAX_LENGTH,
    ),
    replacement=AdminRoleMenuAction(
        label="Replacement role", tooltip="Reassign affected users to this role."
    ),
)


ADMIN_MENU_ACTION_DEFINITIONS: tuple[AdminMenuActionDefinition, ...] = (
    {
        "id": "grid_settings",
        "label": "Grid settings",
        "tooltip": "Edit the grid title, description, message of the day, and starting square.",
        "permission": "server.manage_settings",
    },
    {
        "id": "list_users",
        "label": "List users",
        "tooltip": "List registered users with role, status, and last-seen presence.",
        "permission": "user.list",
    },
    {
        "id": "manage_roles",
        "label": "Role management",
        "tooltip": "Manage roles and their permission sets.",
        "permission": "role.manage",
    },
    {
        "id": "change_user_role",
        "label": "Change user role",
        "tooltip": "Change a user's assigned role.",
        "permission": "user.change_role",
    },
    {
        "id": "ban_user",
        "label": "Ban user",
        "tooltip": "Disable a user account.",
        "permission": "user.ban_unban",
    },
    {
        "id": "unban_user",
        "label": "Unban user",
        "tooltip": "Re-enable a disabled user account.",
        "permission": "user.ban_unban",
    },
    {
        "id": "delete_account",
        "label": "Delete account",
        "tooltip": "Delete a user account permanently.",
        "permission": "account.delete.any",
    },
)

ITEM_MANAGEMENT_ACTION_DEFINITIONS: tuple[ItemManagementActionDefinition, ...] = (
    {
        "id": "duplicate",
        "label": "Duplicate here",
        "tooltip": "Create an independent copy on your square. You own the copy.",
        "anyPermission": "item.create",
        "ownPermission": "item.create",
    },
    {
        "id": "duplicate_linked",
        "label": "Duplicate linked here",
        "tooltip": "Place a new item on your square using the same shared authored definition.",
        "anyPermission": "item.create",
        "ownPermission": "item.create",
    },
    {
        "id": "transfer",
        "label": "Transfer ownership",
        "tooltip": "Transfer ownership of this item to another user.",
        "anyPermission": "item.transfer.any",
        "ownPermission": "item.transfer.own",
    },
    {
        "id": "hand",
        "label": "Hand to user",
        "tooltip": "Hand this item to a nearby user.",
        "anyPermission": "item.pickup_drop.any",
        "ownPermission": "item.pickup_drop.own",
    },
    {
        "id": "delete",
        "label": "Delete item",
        "tooltip": "Delete this item from the world.",
        "anyPermission": "item.delete.any",
        "ownPermission": "item.delete.own",
    },
)


def presence_label(online: bool, last_seen_ms: int, now_ms: int) -> str:
    """Describe presence at the instant the grid produces a user roster."""
    if online:
        return "last seen now"
    if last_seen_ms <= 0:
        return "last seen unknown"
    minutes = max(0, now_ms - last_seen_ms) // 60_000
    if minutes == 0:
        return "last seen just now"
    if minutes >= 1440:
        value, unit = minutes // 1440, "day"
    elif minutes >= 60:
        value, unit = minutes // 60, "hour"
    else:
        value, unit = minutes, "minute"
    return f"last seen {value} {unit}{'s' if value != 1 else ''} ago"


def admin_menu_actions(permissions: set[str]) -> list[ContextActionDescriptor]:
    """Build current root actions with client or server-owned executors."""
    result = []
    for action in ADMIN_MENU_ACTION_DEFINITIONS:
        if action["permission"] not in permissions:
            continue
        executor: ContextActionExecutor
        if action["id"] == "grid_settings":
            executor = ClientActionExecutor(adapter="admin.grid-settings", data={})
        else:
            executor = InteractionActionExecutor(
                action=InteractionAction(
                    id="admin.open", data={"action": action["id"]}
                ),
                pendingMessage=(
                    "Loading roles."
                    if action["id"] == "manage_roles"
                    else "Loading users."
                ),
            )
        result.append(
            ContextActionDescriptor(
                id=action["id"],
                label=action["label"],
                tooltip=action["tooltip"],
                executor=executor,
            )
        )
    return result


def account_deletion(username: str, user_id: str) -> AccountDeletionConfirmation:
    """Return the ordered confirmation for the currently selected account."""
    return AccountDeletionConfirmation(
        title=f"Delete account {username}?",
        choices=[
            AccountDeletionChoice(
                id="no",
                label="No",
                tooltip="Keep this account.",
                executor=ClientActionExecutor(
                    adapter="admin.cancel", data={"userId": user_id}
                ),
            ),
            AccountDeletionChoice(
                id="yes",
                label=f"Yes, delete {username}",
                tooltip="Permanently delete this account.",
                executor=InteractionActionExecutor(
                    action=InteractionAction(
                        id="admin.user.delete", data={"userId": user_id}
                    ),
                    pendingMessage="Deleting account.",
                ),
            ),
        ],
    )
