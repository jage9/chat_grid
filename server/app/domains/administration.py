"""Administrative offers and mutations against current roles, grants and accounts."""

from __future__ import annotations

import logging
from collections.abc import Awaitable, Callable, Iterable
from dataclasses import dataclass

from ..auth_service import AuthError, AuthService
from ..client import ClientConnection
from ..delivery import Delivery
from ..packet_handlers import PacketHandlers
from ..protocol_models.administration import (
    AdminRequest,
    AdminActionResultPacket,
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
    AdminRolesListResultPacket,
    AdminUsersListResultPacket,
    AdminUserSummary,
)
from ..protocol_models.administration import AdminActionName
from ..protocol_models.chat import BroadcastChatMessagePacket
from ..ui_metadata import ADMIN_ROLE_ACTIONS, presence_label, account_deletion

LOGGER = logging.getLogger("chgrid.server")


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
            AdminRoleCreatePacket, self._role_create, owner="administration"
        )
        handlers.register(
            AdminRoleUpdatePermissionsPacket,
            self._role_update_permissions,
            owner="administration",
        )
        handlers.register(
            AdminRoleDeletePacket, self._role_delete, owner="administration"
        )
        handlers.register(
            AdminUserSetRolePacket, self._user_set_role, owner="administration"
        )
        handlers.register(AdminUserBanPacket, self._user_ban, owner="administration")
        handlers.register(
            AdminUserUnbanPacket, self._user_unban, owner="administration"
        )
        handlers.register(
            AdminUserDeletePacket, self._user_delete, owner="administration"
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
            ),
        )

    async def _deny(
        self,
        client: ClientConnection,
        packet: AdminRequest,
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
        elif self.services.has_permission(client, "role.manage"):
            for choice in roles:
                if not choice.deleteAction.unavailableMessage:
                    choice.replacementRoles = [
                        name for name in role_choices if name != choice.name
                    ]
                    if not choice.replacementRoles:
                        choice.deleteAction.unavailableMessage = (
                            "No replacement role available."
                        )
        await self.services.delivery.send(
            client,
            AdminRolesListResultPacket(
                type="admin_roles_list",
                requestId=packet.requestId,
                roles=roles,
                permissionKeys=self._permission_keys(client.permissions or set()),
                permissionTooltips=self.services.auth.list_all_permission_descriptions(),
                roleActions=ADMIN_ROLE_ACTIONS,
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
            presence = presence_label(
                bool(entry["online"]), int(entry["lastSeenAt"]), now_ms
            )
            user_summaries.append(
                AdminUserSummary.model_validate(
                    {
                        **entry,
                        "label": f"{entry['username']}, {entry['role']}, {entry['status']}, {presence}",
                        "deleteConfirmation": account_deletion(str(entry["username"]))
                        if packet.action == "delete_account"
                        else None,
                    }
                )
            )
        await self.services.delivery.send(
            client,
            AdminUsersListResultPacket(
                type="admin_users_list",
                users=user_summaries,
                requestId=packet.requestId,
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
                message="This permission changed. Review its current value.",
                request_id=packet.requestId,
                permission_value=RolePermissionValue(
                    role=role.name, permission=packet.permission, enabled=enabled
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
        target_id = packet.userId
        target = self.services.auth.get_user_by_id(target_id)
        if target is None:
            await self._deny(
                client, packet, "user_delete", "This account is no longer available."
            )
            return
        try:
            username = self.services.auth.delete_user(
                target.username, actor_user_id=client.user_id
            )
        except AuthError as exc:
            await self._deny(client, packet, "user_delete", str(exc))
            return
        if target_id:
            await self.services.revoke_connections(target_id, "Account deleted.")
        LOGGER.info("user deleted actor=%s target=%s", client.user_id, username)
        await self._send_result(
            client,
            ok=True,
            request_id=packet.requestId,
            action="user_delete",
            message=f"Deleted account {username}.",
        )
        return
