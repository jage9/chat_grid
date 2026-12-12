"""Administrative offers and mutations against current roles, grants and accounts."""

from __future__ import annotations

import logging
from collections import Counter
from collections.abc import Awaitable, Callable, Iterable
from dataclasses import dataclass
from typing import TYPE_CHECKING, Literal, Protocol
from pydantic import ValidationError

from ..auth_service import AuthError, AuthService
from ..client import ClientConnection
from ..delivery import Delivery
from ..item_catalog import ITEM_TYPE_LABELS
from ..packet_handlers import PacketHandlers
from ..protocol_models.administration import (
    AdminActionResultPacket,
    AdminChoiceMenu,
    AdminRoleActions,
    AdminRoleEditorAction,
    AdminRoleNameField,
    AdminRoleSummary,
    RolePermissionValue,
    AdminRolesListPacket,
    AdminUsersListPacket,
    AdminRoleCreatePacket,
    AdminRoleUpdatePermissionsPacket,
    AdminRoleDeletePacket,
    AdminUserSetRolePacket,
    AdminUserBanPacket,
    AdminUserUnbanPacket,
    AdminUserDeletePacket,
    AdminInteractionPacket,
    AdminRolesListResultPacket,
    AdminUsersListResultPacket,
    AdminUserSummary,
)
from ..protocol_models.administration import AdminActionName
from ..protocol_models.chat import BroadcastChatMessagePacket
from ..protocol_models.context_actions import (
    ClientActionExecutor,
    ContextActionDescriptor,
    ContextActionExecutor,
    InteractionAction,
    InteractionActionExecutor,
)
from ..ui_metadata import (
    ADMIN_MENU_ACTION_DEFINITIONS,
    presence_label,
    account_deletion,
)
from ..names import ROLE_NAME_MAX_LENGTH, ROLE_NAME_MIN_LENGTH
from ..protocol_models.items import WorldItem

if TYPE_CHECKING:
    from ..item_runtime import ItemRuntime

LOGGER = logging.getLogger("chgrid.server")

# Each Recover stowed items step and the exact data its offer carries.
RECOVERY_STEPS: dict[str, set[str]] = {
    "admin.recover.holder": {"holderId"},
    "admin.recover.item": {"holderId", "itemId"},
    "admin.recover.place": {"holderId", "itemId"},
    "admin.recover.return": {"holderId", "itemId"},
}


class CorrelatedRequest(Protocol):
    """The request ID carried by wire and internal administration requests."""

    requestId: str | None


@dataclass(frozen=True)
class AdministrationServices:
    """Authentication state plus the session effects an administrative commit needs."""

    auth: AuthService
    delivery: Delivery
    clients: Callable[[], Iterable[ClientConnection]]
    refresh_permissions: Callable[[ClientConnection], list[str]]
    has_permission: Callable[[ClientConnection, str], bool]
    sync_permissions: Callable[[list[str]], Awaitable[None]]
    revoke_connections: Callable[[str, str], Awaitable[None]]
    items: ItemRuntime


class AdministrationDomain:
    """Own role/account choices and mutations; transport gates remain in the entry point."""

    def __init__(self, services: AdministrationServices) -> None:
        self.services = services

    def register(self, handlers: PacketHandlers) -> None:
        """Declare one typed callback for every administrative request."""
        handlers.register(
            AdminRolesListPacket, self._roles_list, owner="administration"
        )
        handlers.register(
            AdminUsersListPacket, self._users_list, owner="administration"
        )
        handlers.register(
            AdminInteractionPacket, self._interaction, owner="administration"
        )

    def _role_choices(self, client: ClientConnection) -> dict[str, AdminRoleSummary]:
        choices = {}
        for record in self.services.auth.list_roles_with_counts():
            summary = AdminRoleSummary.model_validate(record)
            if client.role == "admin" or (
                summary.name != "admin"
                and set(summary.permissions).issubset(client.permissions or set())
            ):
                choices[summary.name] = summary
        return choices

    def _project_role_actions(
        self,
        role: AdminRoleSummary,
        choices: dict[str, AdminRoleSummary],
        client: ClientConnection,
    ) -> None:
        """Attach permission, deletion, and replacement offers for this viewer."""
        role.editorActions = [
            self._permission_editor_action(role, permission)
            for permission in self._permission_keys(client.permissions)
        ]
        delete = self.services.auth.role_delete_action(role.name)
        if delete.get("unavailableMessage"):
            delete_executor: ContextActionExecutor = ClientActionExecutor(
                adapter="admin.denial", data={"message": delete["unavailableMessage"]}
            )
            replacements = []
        else:
            replacements = [
                choice for choice in choices.values() if choice.id != role.id
            ]
            if not replacements:
                delete_executor = ClientActionExecutor(
                    adapter="admin.denial",
                    data={"message": "No replacement role available."},
                )
            else:
                delete_executor = ClientActionExecutor(
                    adapter="admin.role-replacements",
                    data={
                        "roleId": str(role.id),
                        "title": "Replacement role",
                        "tooltip": "Reassign affected users to this role.",
                    },
                )
        role.editorActions.append(
            AdminRoleEditorAction(
                id="delete",
                label=delete["label"],
                tooltip=delete["tooltip"],
                executor=delete_executor,
            )
        )
        role.replacementActions = [
            ContextActionDescriptor(
                id=str(choice.id),
                label=choice.name,
                tooltip=f"Reassign users from {role.name} to {choice.name} before deleting.",
                executor=InteractionActionExecutor(
                    action=InteractionAction(
                        id="admin.role.delete",
                        data={
                            "roleId": str(role.id),
                            "replacementRoleId": str(choice.id),
                        },
                    ),
                    pendingMessage="Deleting role.",
                ),
            )
            for choice in replacements
        ]

    def _permission_editor_action(
        self, role: AdminRoleSummary, permission: str
    ) -> AdminRoleEditorAction:
        """Offer one currently authorized permission toggle or its denial feedback."""
        enabled = permission in role.permissions
        locked_message = self.services.auth.permission_edit_denial(role.name)
        descriptions = self.services.auth.list_all_permission_descriptions()
        executor: ContextActionExecutor
        if locked_message:
            executor = ClientActionExecutor(
                adapter="admin.denial", data={"message": locked_message}
            )
        else:
            executor = InteractionActionExecutor(
                action=InteractionAction(
                    id="admin.role.permission",
                    data={
                        "roleId": str(role.id),
                        "permission": permission,
                        "expectedEnabled": str(enabled).lower(),
                    },
                ),
                pendingMessage="Updating role permission.",
            )
        return AdminRoleEditorAction(
            id=permission,
            label=permission,
            tooltip=descriptions.get(permission, permission),
            enabled=enabled,
            executor=executor,
        )

    @staticmethod
    def _permission_keys(values: set[str] | None) -> list[str]:
        return sorted(str(value) for value in values or () if str(value).strip())

    def _online_user_ids(self) -> set[str]:
        """Return accounts currently present on the grid."""
        return {
            client.user_id
            for client in self.services.clients()
            if client.world_ready and client.user_id
        }

    async def _announce_role_promotions(
        self,
        user_ids: list[str],
        previous: AdminRoleSummary,
        assigned: AdminRoleSummary,
    ) -> None:
        """Tell the grid when an online member gains a strictly more capable role."""
        if not set(previous.permissions) < set(assigned.permissions):
            return
        for user_id in user_ids:
            if user_id not in self._online_user_ids():
                continue
            user = self.services.auth.get_user_by_id(user_id)
            if user is not None and user.role == assigned.name:
                await self.services.delivery.broadcast(
                    BroadcastChatMessagePacket(
                        type="chat_message",
                        system=True,
                        sound="notify",
                        message=f"{user.last_nickname or user.username} was promoted to {assigned.name}.",
                    )
                )

    async def _send_result(
        self,
        client: ClientConnection,
        *,
        ok: bool,
        action: AdminActionName,
        message: str,
        permission_value: RolePermissionValue | None = None,
        request_id: str | None = None,
        menu: AdminChoiceMenu | None = None,
    ) -> None:
        """Send one structured admin action result packet to caller."""

        await self.services.delivery.send(
            client,
            AdminActionResultPacket(
                type="admin_action_result",
                ok=ok,
                action=action,
                message=message,
                permissionValue=permission_value,
                requestId=request_id,
                menu=menu,
            ),
        )

    async def _deny(
        self,
        client: ClientConnection,
        packet: CorrelatedRequest,
        action: AdminActionName,
        message: str,
    ) -> None:
        await self._send_result(
            client,
            ok=False,
            action=action,
            message=message,
            request_id=packet.requestId,
        )

    async def _interaction(
        self, client: ClientConnection, packet: AdminInteractionPacket
    ) -> None:
        """Dispatch only current server-offered admin actions to rechecking handlers."""
        self.services.refresh_permissions(client)
        action, data = packet.action.id, packet.action.data
        request_id = packet.requestId
        root_actions = {row["id"]: row for row in ADMIN_MENU_ACTION_DEFINITIONS}

        def deny(message: str = "This administration action is no longer available."):
            return self._send_result(
                client,
                ok=False,
                request_id=request_id,
                action="user_list",
                message=message,
            )

        if action == "admin.open" and set(data) == {"action"}:
            root_id = data["action"]
            offer = root_actions.get(root_id)
            if offer is None or not self.services.has_permission(
                client, offer["permission"]
            ):
                await deny("Not authorized.")
                return
            if root_id == "manage_roles":
                await self._roles_list(
                    client,
                    AdminRolesListPacket(type="admin_roles_list", requestId=request_id),
                )
            elif root_id == "recover_items":
                await self._recover(client, None, data, request_id)
            else:
                operation_by_id: dict[
                    str, Literal["set_role", "ban", "unban", "delete_account"] | None
                ] = {
                    "list_users": None,
                    "change_user_role": "set_role",
                    "ban_user": "ban",
                    "unban_user": "unban",
                    "delete_account": "delete_account",
                }
                if root_id not in operation_by_id:
                    await deny()
                    return
                operation = operation_by_id[root_id]
                await self._users_list(
                    client,
                    AdminUsersListPacket(
                        type="admin_users_list", requestId=request_id, action=operation
                    ),
                )
            return

        if action in RECOVERY_STEPS and set(data) == RECOVERY_STEPS[action]:
            await self._recover(client, action, data, request_id)
            return
        if action == "admin.user.roles" and set(data) == {"userId"}:
            await self._roles_list(
                client,
                AdminRolesListPacket(
                    type="admin_roles_list", requestId=request_id, userId=data["userId"]
                ),
            )
            return
        if action == "admin.role.create" and not data and packet.value is not None:
            try:
                creation = AdminRoleCreatePacket(
                    requestId=request_id, name=packet.value
                )
            except ValidationError:
                await deny("Enter a valid role name.")
                return
            await self._role_create(client, creation)
            return
        if action == "admin.role.permission" and set(data) == {
            "roleId",
            "permission",
            "expectedEnabled",
        }:
            try:
                role_id = int(data["roleId"])
                expected = data["expectedEnabled"]
                if (
                    str(role_id) != data["roleId"]
                    or role_id <= 0
                    or expected not in {"true", "false"}
                ):
                    raise ValueError
            except ValueError:
                await deny("That role permission action is no longer available.")
                return
            try:
                toggle = AdminRoleUpdatePermissionsPacket(
                    requestId=request_id,
                    roleId=role_id,
                    permission=data["permission"],
                    expectedEnabled=expected == "true",
                )
            except ValidationError:
                await deny("That role permission action is no longer available.")
                return
            await self._role_update_permissions(client, toggle)
            return
        if action == "admin.role.delete" and set(data) == {
            "roleId",
            "replacementRoleId",
        }:
            try:
                role_id = int(data["roleId"])
                replacement_id = int(data["replacementRoleId"])
                if (
                    str(role_id) != data["roleId"]
                    or role_id <= 0
                    or str(replacement_id) != data["replacementRoleId"]
                    or replacement_id <= 0
                ):
                    raise ValueError
            except ValueError:
                await deny("That role or replacement is no longer available.")
                return
            await self._role_delete(
                client,
                AdminRoleDeletePacket(
                    requestId=request_id,
                    roleId=role_id,
                    replacementRoleId=replacement_id,
                ),
            )
            return
        if action == "admin.user.assign_role" and set(data) == {"userId", "roleId"}:
            try:
                role_id = int(data["roleId"])
                if str(role_id) != data["roleId"] or role_id <= 0:
                    raise ValueError
            except ValueError:
                await deny("That role assignment is no longer available.")
                return
            await self._user_set_role(
                client,
                AdminUserSetRolePacket(
                    requestId=request_id, userId=data["userId"], roleId=role_id
                ),
            )
            return
        if action in {"admin.user.ban", "admin.user.unban", "admin.user.delete"}:
            if set(data) != {"userId"}:
                await deny("That administration action is invalid.")
                return
            target_id = data["userId"]
            if action == "admin.user.ban":
                await self._user_ban(
                    client, AdminUserBanPacket(requestId=request_id, userId=target_id)
                )
            elif action == "admin.user.unban":
                await self._user_unban(
                    client,
                    AdminUserUnbanPacket(requestId=request_id, userId=target_id),
                )
            else:
                await self._user_delete(
                    client,
                    AdminUserDeletePacket(requestId=request_id, userId=target_id),
                )
            return
        await deny()

    async def _roles_list(
        self, client: ClientConnection, packet: AdminRolesListPacket
    ) -> None:
        """Apply the current authorized roles list request."""
        self.services.refresh_permissions(client)

        role_choices = self._role_choices(client)
        if not (
            self.services.has_permission(client, "role.manage")
            or self.services.has_permission(client, "user.change_role")
        ):
            await self._deny(
                client, packet, "role_update_permissions", "Not authorized."
            )
            return
        roles = list(role_choices.values())
        if packet.userId is not None:
            target = self.services.auth.get_user_by_id(packet.userId)
            if (
                not self.services.has_permission(client, "user.change_role")
                or not target
                or target.role not in role_choices
            ):
                await self._deny(
                    client,
                    packet,
                    "user_set_role",
                    "That role assignment is outside your grants.",
                )
                return
            if self.services.auth.is_last_active_admin(target.role, target.status):
                roles = [role for role in roles if role.name == "admin"]
            for role in roles:
                role.executor = InteractionActionExecutor(
                    action=InteractionAction(
                        id="admin.user.assign_role",
                        data={"userId": packet.userId, "roleId": str(role.id)},
                    ),
                    pendingMessage="Assigning role.",
                )
        role_manage = self.services.has_permission(client, "role.manage")
        if role_manage and packet.userId is None:
            for choice in roles:
                self._project_role_actions(choice, role_choices, client)
        await self.services.delivery.send(
            client,
            AdminRolesListResultPacket(
                type="admin_roles_list",
                requestId=packet.requestId,
                roles=roles,
                permissionKeys=self._permission_keys(client.permissions or set()),
                permissionTooltips=self.services.auth.list_all_permission_descriptions(),
                roleActions=AdminRoleActions(
                    add=AdminRoleNameField(
                        id="add",
                        label="Add role",
                        tooltip="Create a new role.",
                        executor=InteractionActionExecutor(
                            action=InteractionAction(id="admin.role.create"),
                            pendingMessage="Creating role.",
                        ),
                        fieldLabel="Role name",
                        minLength=ROLE_NAME_MIN_LENGTH,
                        maxLength=ROLE_NAME_MAX_LENGTH,
                    )
                    if role_manage
                    else None,
                ),
                userId=packet.userId,
            ),
        )
        return

    async def _users_list(
        self, client: ClientConnection, packet: AdminUsersListPacket
    ) -> None:
        """Apply the current authorized users list request."""
        self.services.refresh_permissions(client)

        role_choices = self._role_choices(client) if packet.action == "set_role" else {}
        action_permissions: dict[str | None, tuple[str, AdminActionName]] = {
            None: ("user.list", "user_list"),
            "set_role": ("user.change_role", "user_set_role"),
            "ban": ("user.ban_unban", "user_ban"),
            "unban": ("user.ban_unban", "user_unban"),
            "delete_account": ("account.delete.any", "user_delete"),
        }
        required_permission, denied_action = action_permissions[packet.action]
        if not self.services.has_permission(client, required_permission):
            await self._deny(client, packet, denied_action, "Not authorized.")
            return
        users = self.services.auth.list_users_for_admin()
        online_user_ids = self._online_user_ids()
        for entry in users:
            entry["online"] = str(entry["id"]) in online_user_ids
        if packet.action == "ban":
            users = [entry for entry in users if str(entry.get("status")) == "active"]
        elif packet.action == "unban":
            users = [entry for entry in users if str(entry.get("status")) == "disabled"]
        elif packet.action == "set_role":
            users = [entry for entry in users if entry.get("role") in role_choices]
        if packet.action in {"ban", "delete_account"}:
            users = [
                entry
                for entry in users
                if not self.services.auth.is_last_active_admin(
                    str(entry["role"]), str(entry["status"])
                )
            ]
        now_ms = self.services.auth.now_ms()
        user_summaries = []
        for entry in users:
            target_id = str(entry["id"])
            presence = presence_label(
                bool(entry["online"]), int(entry["lastSeenAt"]), now_ms
            )
            executor: ContextActionExecutor | None = None
            if packet.action == "set_role":
                executor = InteractionActionExecutor(
                    action=InteractionAction(
                        id="admin.user.roles", data={"userId": target_id}
                    ),
                    pendingMessage="Loading roles.",
                )
            elif packet.action == "ban":
                executor = InteractionActionExecutor(
                    action=InteractionAction(
                        id="admin.user.ban", data={"userId": target_id}
                    ),
                    pendingMessage="Banning account.",
                )
            elif packet.action == "unban":
                executor = InteractionActionExecutor(
                    action=InteractionAction(
                        id="admin.user.unban", data={"userId": target_id}
                    ),
                    pendingMessage="Unbanning account.",
                )
            elif packet.action == "delete_account":
                executor = ClientActionExecutor(
                    adapter="admin.account-confirm", data={"userId": target_id}
                )
            user_summaries.append(
                AdminUserSummary.model_validate(
                    {
                        **entry,
                        "label": f"{entry['username']}, {entry['role']}, {entry['status']}, {presence}",
                        "deleteConfirmation": account_deletion(
                            str(entry["username"]), target_id
                        )
                        if packet.action == "delete_account"
                        else None,
                        "executor": executor,
                    }
                )
            )
        await self.services.delivery.send(
            client,
            AdminUsersListResultPacket(
                type="admin_users_list",
                users=user_summaries,
                requestId=packet.requestId,
                operation=packet.action,
            ),
        )
        return

    async def _role_create(
        self, client: ClientConnection, packet: AdminRoleCreatePacket
    ) -> None:
        """Apply the current authorized role create request."""
        self.services.refresh_permissions(client)

        if not self.services.has_permission(client, "role.manage"):
            await self._deny(client, packet, "role_create", "Not authorized.")
            return
        try:
            created = self.services.auth.create_role(packet.name)
        except AuthError as exc:
            await self._deny(client, packet, "role_create", str(exc))
            return
        LOGGER.info("role created actor=%s role=%s", client.user_id, created["name"])
        await self._send_result(
            client,
            ok=True,
            request_id=packet.requestId,
            action="role_create",
            message=f"Created role {created['name']}.",
        )
        return

    async def _role_update_permissions(
        self, client: ClientConnection, packet: AdminRoleUpdatePermissionsPacket
    ) -> None:
        """Apply the current authorized role update permissions request."""
        self.services.refresh_permissions(client)

        role_choices = self._role_choices(client)
        roles_by_id = {role.id: role for role in role_choices.values()}
        if not self.services.has_permission(client, "role.manage"):
            await self._deny(
                client, packet, "role_update_permissions", "Not authorized."
            )
            return
        role = roles_by_id.get(packet.roleId)
        if role is None or not self.services.has_permission(client, packet.permission):
            await self._deny(
                client,
                packet,
                "role_update_permissions",
                "That permission or role is outside your grants.",
            )
            return
        enabled = packet.permission in role.permissions
        if packet.expectedEnabled != enabled:
            await self._send_result(
                client,
                ok=False,
                action="role_update_permissions",
                message="Permission changed. Review and retry.",
                request_id=packet.requestId,
                permission_value=RolePermissionValue(
                    role=role.name,
                    permission=packet.permission,
                    enabled=enabled,
                    editorAction=self._permission_editor_action(
                        role, packet.permission
                    ),
                ),
            )
            return
        enabled = not enabled
        affected_user_ids = self.services.auth.list_connected_user_ids_for_role(
            role.name
        )
        try:
            self.services.auth.set_role_permission(
                role.name, packet.permission, enabled
            )
        except AuthError as exc:
            await self._deny(client, packet, "role_update_permissions", str(exc))
            return
        LOGGER.info(
            "role permission updated actor=%s role=%s permission=%s enabled=%s",
            client.user_id,
            role.name,
            packet.permission,
            enabled,
        )
        await self.services.sync_permissions(affected_user_ids)
        role.permissions = sorted(
            (set(role.permissions) - {packet.permission})
            if not enabled
            else (set(role.permissions) | {packet.permission})
        )
        await self._send_result(
            client,
            ok=True,
            request_id=packet.requestId,
            action="role_update_permissions",
            message=f"Updated permissions for {role.name}.",
            permission_value=RolePermissionValue(
                role=role.name,
                permission=packet.permission,
                enabled=enabled,
                editorAction=self._permission_editor_action(role, packet.permission),
            ),
        )
        return

    async def _role_delete(
        self, client: ClientConnection, packet: AdminRoleDeletePacket
    ) -> None:
        """Apply the current authorized role delete request."""
        self.services.refresh_permissions(client)

        role_choices = self._role_choices(client)
        roles_by_id = {role.id: role for role in role_choices.values()}
        if not self.services.has_permission(client, "role.manage"):
            await self._deny(client, packet, "role_delete", "Not authorized.")
            return
        role = roles_by_id.get(packet.roleId)
        replacement_role = roles_by_id.get(packet.replacementRoleId)
        if role is None or replacement_role is None:
            await self._deny(
                client,
                packet,
                "role_delete",
                "That role or replacement is outside your grants.",
            )
            return
        try:
            affected_usernames, replacement = self.services.auth.delete_role(
                role.name, replacement_role.name
            )
        except AuthError as exc:
            await self._deny(client, packet, "role_delete", str(exc))
            return
        affected_ids = [
            user_id
            for username in affected_usernames
            for user_id in [self.services.auth.get_user_id_by_username(username)]
            if user_id is not None
        ]
        await self.services.sync_permissions(affected_ids)
        await self._announce_role_promotions(affected_ids, role, replacement_role)
        LOGGER.info(
            "role deleted actor=%s role=%s replacement=%s affected=%d",
            client.user_id,
            role.name,
            replacement,
            len(affected_usernames),
        )
        await self._send_result(
            client,
            ok=True,
            request_id=packet.requestId,
            action="role_delete",
            message=f"Deleted role {role.name}; reassigned {len(affected_usernames)} users to {replacement}.",
        )
        return

    async def _user_set_role(
        self, client: ClientConnection, packet: AdminUserSetRolePacket
    ) -> None:
        """Apply the current authorized user set role request."""
        self.services.refresh_permissions(client)

        role_choices = self._role_choices(client)
        roles_by_id = {role.id: role for role in role_choices.values()}
        if not self.services.has_permission(client, "user.change_role"):
            await self._deny(client, packet, "user_set_role", "Not authorized.")
            return
        target_id = packet.userId
        target = self.services.auth.get_user_by_id(target_id)
        if target is None:
            await self._deny(
                client, packet, "user_set_role", "This account is no longer available."
            )
            return
        role = roles_by_id.get(packet.roleId)
        if role is None or (target.role not in role_choices):
            await self._deny(
                client,
                packet,
                "user_set_role",
                "That role assignment is outside your grants.",
            )
            return
        try:
            username = self.services.auth.set_user_role(
                target.username, role.name, actor_user_id=client.user_id
            )
        except AuthError as exc:
            await self._deny(client, packet, "user_set_role", str(exc))
            return
        if target_id:
            await self.services.sync_permissions([target_id])
            await self._announce_role_promotions(
                [target_id], role_choices[target.role], role
            )
        LOGGER.info(
            "user role changed actor=%s target=%s role=%s",
            client.user_id,
            username,
            role.name,
        )
        await self._send_result(
            client,
            ok=True,
            request_id=packet.requestId,
            action="user_set_role",
            message=f"Set role for {username} to {role.name}.",
        )
        return

    async def _user_ban(
        self, client: ClientConnection, packet: AdminUserBanPacket
    ) -> None:
        """Apply the current authorized user ban request."""
        self.services.refresh_permissions(client)

        if not self.services.has_permission(client, "user.ban_unban"):
            await self._deny(client, packet, "user_ban", "Not authorized.")
            return
        target_id = packet.userId
        target = self.services.auth.get_user_by_id(target_id)
        if target is None:
            await self._deny(
                client, packet, "user_ban", "This account is no longer available."
            )
            return
        if self.services.auth.is_last_active_admin(target.role, target.status):
            await self._deny(
                client,
                packet,
                "user_ban",
                "The last active administrator cannot be banned.",
            )
            return
        if target.status != "active":
            await self._deny(
                client,
                packet,
                "user_ban",
                "Account status changed. Refresh the user list.",
            )
            return
        try:
            username = self.services.auth.set_user_status(target.username, "disabled")
        except AuthError as exc:
            await self._deny(client, packet, "user_ban", str(exc))
            return
        if target_id:
            await self.services.revoke_connections(target_id, "Account is disabled.")
        LOGGER.info("user banned actor=%s target=%s", client.user_id, username)
        await self._send_result(
            client,
            ok=True,
            request_id=packet.requestId,
            action="user_ban",
            message=f"Banned {username}.",
        )
        return

    async def _user_unban(
        self, client: ClientConnection, packet: AdminUserUnbanPacket
    ) -> None:
        """Apply the current authorized user unban request."""
        self.services.refresh_permissions(client)

        if not self.services.has_permission(client, "user.ban_unban"):
            await self._deny(client, packet, "user_unban", "Not authorized.")
            return
        target_id = packet.userId
        target = self.services.auth.get_user_by_id(target_id)
        if target is None:
            await self._deny(
                client, packet, "user_unban", "This account is no longer available."
            )
            return
        if target.status != "disabled":
            await self._deny(
                client,
                packet,
                "user_unban",
                "Account status changed. Refresh the user list.",
            )
            return
        try:
            username = self.services.auth.set_user_status(target.username, "active")
        except AuthError as exc:
            await self._deny(client, packet, "user_unban", str(exc))
            return
        if target_id:
            await self.services.sync_permissions([target_id])
        LOGGER.info("user unbanned actor=%s target=%s", client.user_id, username)
        await self._send_result(
            client,
            ok=True,
            request_id=packet.requestId,
            action="user_unban",
            message=f"Unbanned {username}.",
        )
        return

    async def _user_delete(
        self, client: ClientConnection, packet: AdminUserDeletePacket
    ) -> None:
        """Apply the current authorized user delete request."""
        self.services.refresh_permissions(client)

        if not self.services.has_permission(client, "account.delete.any"):
            await self._deny(client, packet, "user_delete", "Not authorized.")
            return
        target = self.services.auth.get_user_by_id(packet.userId)
        if target is None:
            await self._deny(
                client, packet, "user_delete", "This account is no longer available."
            )
            return
        if self.services.auth.is_last_active_admin(target.role, target.status):
            await self._deny(
                client,
                packet,
                "user_delete",
                "The last active administrator cannot be deleted.",
            )
            return
        try:
            username = self.services.auth.delete_user(
                target.username, actor_user_id=client.user_id
            )
        except AuthError as exc:
            await self._deny(client, packet, "user_delete", str(exc))
            return
        await self.services.revoke_connections(target.id, "Account deleted.")
        # Offline inventory can return now. Bound items return on disconnect.
        recovered = self.services.items.recover_orphaned(target.id)
        await self.services.items.publish_recovered(recovered)
        LOGGER.info("user deleted actor=%s target=%s", client.user_id, username)
        await self._send_result(
            client,
            ok=True,
            request_id=packet.requestId,
            action="user_delete",
            message=f"Deleted account {username}.",
        )
        return

    def _holder_name(self, holder: str) -> str:
        return (
            self.services.auth.get_username_by_id(holder) or f"Deleted account {holder}"
        )

    def _holders_menu(self) -> AdminChoiceMenu | None:
        """Accounts holding stowed items, by account name."""
        rows = sorted(
            (
                (self._holder_name(holder), holder, len(held))
                for holder, held in self.services.items.item_service.stowed.items()
                if held
            ),
            key=lambda row: (row[0].casefold(), row[1]),
        )
        if not rows:
            return None
        return AdminChoiceMenu(
            title="Stowed items",
            choices=[
                ContextActionDescriptor(
                    id=holder,
                    label=f"{name}, {count} item{'' if count == 1 else 's'}",
                    tooltip="List the items this account holds while offline.",
                    executor=InteractionActionExecutor(
                        action=InteractionAction(
                            id="admin.recover.holder", data={"holderId": holder}
                        ),
                        pendingMessage="Loading items.",
                    ),
                )
                for name, holder, count in rows
            ],
        )

    def _held_menu(self, holder: str) -> AdminChoiceMenu | None:
        """One account's stowed items by title, owner and quantity; duplicates numbered."""
        held = self.services.items.item_service.stowed.get(holder)
        if not held:
            return None
        quantity_title = self.services.items.quantity_title
        labels = [
            f"{quantity_title(item)} ({ITEM_TYPE_LABELS[item.type]}), owned by {item.createdByName or item.createdBy}"
            for item in held
        ]
        totals, seen = Counter(labels), Counter[str]()
        choices = []
        for index in sorted(
            range(len(held)), key=lambda index: labels[index].casefold()
        ):
            label = labels[index]
            if totals[label] > 1:
                seen[label] += 1
                label = f"{label}, {seen[label]} of {totals[label]}"
            choices.append(
                ContextActionDescriptor(
                    id=held[index].id,
                    label=label,
                    tooltip="Choose where this item goes.",
                    executor=InteractionActionExecutor(
                        action=InteractionAction(
                            id="admin.recover.item",
                            data={"holderId": holder, "itemId": held[index].id},
                        ),
                        pendingMessage="Loading choices.",
                    ),
                )
            )
        return AdminChoiceMenu(
            title=f"Items held by {self._holder_name(holder)}", choices=choices
        )

    def _destination_menu(
        self, client: ClientConnection, holder: str, item: WorldItem
    ) -> AdminChoiceMenu:
        """Both destinations use the same checks here and on submission."""
        items = self.services.items

        def destination(
            step: str, error: str | None, progress: str
        ) -> ContextActionExecutor:
            if error:
                return ClientActionExecutor(
                    adapter="admin.denial", data={"message": error}
                )
            return InteractionActionExecutor(
                action=InteractionAction(
                    id=f"admin.recover.{step}",
                    data={"holderId": holder, "itemId": item.id},
                ),
                pendingMessage=progress,
            )

        return AdminChoiceMenu(
            title=f"Recover {self.services.items.quantity_title(item)}",
            choices=[
                ContextActionDescriptor(
                    id="place",
                    label="Place here",
                    tooltip="Put this item on the square where you stand.",
                    executor=destination(
                        "place",
                        items.recovery_place_error(client, item),
                        "Placing item.",
                    ),
                ),
                ContextActionDescriptor(
                    id="return",
                    label="Return to owner",
                    tooltip="Put this item in its owner's hands, or keep it for them until they log in.",
                    executor=destination(
                        "return",
                        items.recovery_return_error(holder, item),
                        "Returning item.",
                    ),
                ),
            ],
        )

    async def _recover(
        self,
        client: ClientConnection,
        step: str | None,
        data: dict[str, str],
        request_id: str | None,
    ) -> None:
        """Offer or apply one Recover stowed items step against current inventories.

        Every step rechecks the permission and that the holder still holds the
        item offline, so a menu opened before a login or another recovery
        changes nothing.
        """
        items = self.services.items

        async def reply(
            ok: bool, message: str, menu: AdminChoiceMenu | None = None
        ) -> None:
            await self._send_result(
                client,
                ok=ok,
                action="item_recover",
                message=message,
                menu=menu,
                request_id=request_id,
            )

        if not self.services.has_permission(client, "item.recover"):
            await reply(False, "Not authorized.")
            return
        if step is None:
            menu = self._holders_menu()
            await reply(True, menu.title if menu else "No stowed items.", menu)
            return
        holder = data["holderId"]
        if step == "admin.recover.holder":
            menu = self._held_menu(holder)
            if menu is None:
                await reply(False, "That account no longer holds stowed items.")
            else:
                await reply(True, menu.title, menu)
            return
        item = items.item_service.stowed_item(holder, data["itemId"])
        if item is None:
            await reply(False, "That item is no longer stowed.")
            return
        if step == "admin.recover.item":
            menu = self._destination_menu(client, holder, item)
            await reply(True, menu.title, menu)
            return
        placing = step == "admin.recover.place"
        if error := (
            items.recovery_place_error(client, item)
            if placing
            else items.recovery_return_error(holder, item)
        ):
            await reply(False, error)
            return
        # Checked and applied before the first await, so nothing changes in between.
        message = await (
            items.place_stowed(client, holder, item)
            if placing
            else items.return_stowed(client, holder, item)
        )
        LOGGER.info(
            "stowed item recovered actor=%s holder=%s item=%s step=%s",
            client.user_id,
            holder,
            item.id,
            step,
        )
        await reply(True, message)
