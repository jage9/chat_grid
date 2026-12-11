"""Verify simultaneous editor snapshots can submit independent permission edits."""

import json
from pathlib import Path

import pytest

from app.models import (
    AdminActionResultPacket,
    AdminRolesListResultPacket,
    AuthPermissionsPacket,
    BroadcastChatMessagePacket,
    AdminUsersListResultPacket,
    PlatformActionResultPacket,
)
from app.protocol_models.context_actions import ContextActionsResultPacket


def role_permission_action(
    role_id: int, permission: str, expected: bool, request_id="role-change"
):
    """Build the opaque permission intent offered by the role projection."""
    return {
        "type": "admin_interaction",
        "requestId": request_id,
        "action": {
            "id": "admin.role.permission",
            "data": {
                "roleId": str(role_id),
                "permission": permission,
                "expectedEnabled": str(expected).lower(),
            },
        },
    }


def role_delete_action(role_id: int, replacement_id: int, request_id="role-change"):
    """Build the opaque role replacement choice offered by the server."""
    return {
        "type": "admin_interaction",
        "requestId": request_id,
        "action": {
            "id": "admin.role.delete",
            "data": {
                "roleId": str(role_id),
                "replacementRoleId": str(replacement_id),
            },
        },
    }


@pytest.fixture
def world(make_world, tmp_path):
    isolated = make_world(auth_db_path=tmp_path / "auth.db")
    yield isolated
    isolated.server.auth_service.close()


async def test_only_strict_role_promotions_notify_the_grid(world):
    auth = world.server.auth_service
    root = auth.register("rootuser", "password99", role="admin").user
    actor = world.join("Admin", user_id=root.id)
    member = auth.register("member", "password99", role="guest").user
    auth.set_last_nickname(member.id, "River")
    listener = world.join("River", user_id=member.id)
    observer = world.join("Observer")
    for name, permission in (
        ("singer", "voice.send"),
        ("speaker", "voice.send"),
        ("writer", "chat.send"),
    ):
        auth.create_role(name)
        auth.set_role_permission(name, permission, True)

    async def check(packet, message=None):
        packet.setdefault("requestId", "role-change")
        world.transport.clear()
        await world.server._handle_message(actor, json.dumps(packet))
        for client in (actor, listener, observer):
            lines = world.transport.packets_of_type(client, BroadcastChatMessagePacket)
            assert [(p.message, p.system, p.sound) for p in lines] == (
                [(message, True, "notify")] if message else []
            )

    for name, message in (
        ("editor", "River was promoted to editor."),
        ("editor", None),
        ("singer", None),
        ("speaker", None),
        ("writer", None),
    ):
        await check(
            dict(
                type="admin_interaction",
                action={
                    "id": "admin.user.assign_role",
                    "data": {
                        "userId": member.id,
                        "roleId": str(auth.get_role_by_name(name)["id"]),
                    },
                },
            ),
            message,
        )
    offline = auth.register("offline", "password99", role="writer").user
    await check(
        dict(
            type="admin_interaction",
            action={
                "id": "admin.user.assign_role",
                "data": {
                    "userId": offline.id,
                    "roleId": str(auth.get_role_by_name("user")["id"]),
                },
            },
        )
    )
    promoted = auth.get_user_by_id(offline.id)
    assert promoted and promoted.role == "user"
    waiting = auth.register("waiting", "password99", role="writer").user
    world.join("Waiting", user_id=waiting.id, world_ready=False)
    await check(
        role_delete_action(
            auth.get_role_by_name("writer")["id"], auth.get_role_by_name("user")["id"]
        ),
        "River was promoted to user.",
    )
    reassigned = auth.get_user_by_id(waiting.id)
    assert reassigned and reassigned.role == "user"


async def test_builder_categories_and_stale_edit_follow_role_changes(world):
    fixture = Path(__file__).parents[2] / "client/src/input/builderAccess.fixture.json"
    cases = json.loads(fixture.read_text())
    server = world.server
    auth = server.auth_service
    auth.create_role("designer")
    auth.set_role_permission("designer", "world.platform.edit", True)
    account = auth.register("designer", "password99", role="designer").user
    actor = world.join(
        "Designer",
        user_id=account.id,
        role=account.role,
        permissions=set(account.permissions),
    )
    welcome = server._build_ui_definitions(actor)
    assert welcome["builderCatalog"]["root"] == cases["platformOnly"]
    await server._handle_message(
        actor,
        json.dumps(
            dict(
                type="platform_add",
                name="Bridge",
                startX=41,
                startY=4,
                endX=45,
                endY=4,
                z=0,
            )
        ),
    )
    added = world.transport.last_packet_of_type(actor, PlatformActionResultPacket)
    assert added.ok

    auth.set_role_permission("designer", "world.platform.edit", False)
    auth.set_role_permission("designer", "world.structure.edit", True)
    await server._send_auth_permissions(actor)
    refresh = world.transport.last_packet_of_type(actor, AuthPermissionsPacket)
    assert refresh.builderMenu == cases["structure"]
    await server._handle_message(
        actor, json.dumps(dict(type="platform_delete", platformId=added.platformId))
    )
    denied = world.transport.last_packet_of_type(actor, PlatformActionResultPacket)
    assert not denied.ok
    assert added.platformId in server.platform_service.platforms

    auth.set_role_permission("designer", "world.structure.edit", False)
    await server._send_auth_permissions(actor)
    refresh = world.transport.last_packet_of_type(actor, AuthPermissionsPacket)
    assert refresh.builderMenu == cases["revoked"]
    assert refresh.commandAccess["openWorldBuilder"] is not True


async def test_two_role_editors_receive_only_their_accepted_field(world):
    auth = world.server.auth_service
    first = world.join(
        "First", user_id=auth.register("first", "password99", role="admin").user.id
    )
    second = world.join(
        "Second", user_id=auth.register("second", "password99", role="admin").user.id
    )
    stage = auth.create_role("stage")
    for actor, permission in [(first, "chat.send"), (second, "voice.send")]:
        await world.server._handle_message(
            actor,
            json.dumps(role_permission_action(stage["id"], permission, False)),
        )
        reply = world.transport.last_packet_of_type(actor, AdminActionResultPacket)
        assert reply.ok
        assert reply.permissionValue.role == "stage"
        assert reply.permissionValue.permission == permission
        assert reply.permissionValue.enabled is True
        assert reply.permissionValue.editorAction.enabled is True
    current = world.server.auth_service.get_role_by_name("stage")
    assert {"chat.send", "voice.send"} <= set(current["permissions"])


async def test_user_context_actions_follow_target_and_live_chat_grant(world):
    auth = world.server.auth_service
    auth.create_role("visitor")
    account = auth.register("visitor", "password99", role="visitor").user
    actor = world.join(
        "Visitor",
        user_id=account.id,
        role=account.role,
        permissions=set(account.permissions),
    )
    target = world.join("Target", x=25, y=25)

    async def query():
        await world.server._handle_message(
            actor,
            json.dumps(
                {
                    "type": "context_actions",
                    "requestId": "user-actions",
                    "targetKind": "user",
                    "targetId": target.id,
                }
            ),
        )
        return world.transport.last_packet_of_type(actor, ContextActionsResultPacket)

    result = await query()
    assert [row.id for row in result.actions] == ["mute", "unmute", "teleport"]
    for granted in (True, False):
        auth.set_role_permission("visitor", "chat.send", granted)
        await world.server._send_auth_permissions(actor)
        result = await query()
        expected = ["mute", "unmute", "teleport"] + (["message"] if granted else [])
        assert [row.id for row in result.actions] == expected


async def test_delegation_choices_and_mutations_share_current_grants(world):
    auth = world.server.auth_service
    auth.create_role("manager")
    auth.create_role("stage")
    for key in ["chat.send", "role.manage", "user.change_role"]:
        auth.set_role_permission("manager", key, True)
    account = auth.register("manager", "password99", role="manager").user
    actor = world.join("manager", user_id=account.id)
    member = auth.register("member", "password99", role="stage").user

    async def send(packet):
        if packet.get("type") == "admin_interaction":
            packet.setdefault("requestId", "admin-change")
        await world.server._handle_message(actor, json.dumps(packet))

    await send({"type": "admin_roles_list", "requestId": "roles-29"})
    choices = world.transport.last_packet_of_type(actor, AdminRolesListResultPacket)
    assert choices.requestId == "roles-29"
    assert {role.name for role in choices.roles} == {"manager", "stage"}
    stage = next(role for role in choices.roles if role.name == "stage")
    assert [row.label for row in stage.replacementActions] == ["manager"]
    chat_offer = next(row for row in stage.editorActions if row.id == "chat.send")
    assert chat_offer.enabled is False
    assert chat_offer.executor.action.id == "admin.role.permission"
    assert chat_offer.executor.action.data == {
        "roleId": str(stage.id),
        "permission": "chat.send",
        "expectedEnabled": "false",
    }
    assert (
        next(row for row in stage.editorActions if row.id == "delete").executor.adapter
        == "admin.role-replacements"
    )
    assert set(choices.permissionKeys) == set(account.permissions)
    assert choices.roleActions.add.label == "Add role"
    assert choices.roleActions.add.fieldLabel == "Role name"
    assert choices.roleActions.add.executor.action.id == "admin.role.create"
    assert choices.roleActions.add.minLength == 1
    assert choices.roleActions.add.maxLength == 32
    assert choices.roleActions.add.executor.action.data == {}
    assignment = {
        "type": "admin_interaction",
        "action": {
            "id": "admin.user.assign_role",
            "data": {"userId": member.id},
        },
    }
    for packet, allowed in [
        (
            {
                **assignment,
                "action": {
                    **assignment["action"],
                    "data": {
                        "userId": member.id,
                        "roleId": str(stage.id),
                    },
                },
            },
            True,
        ),
        (role_permission_action(stage.id, "chat.send", False), True),
        (
            {
                **assignment,
                "action": {
                    **assignment["action"],
                    "data": {
                        "userId": member.id,
                        "roleId": str(auth.get_role_by_name("admin")["id"]),
                    },
                },
            },
            False,
        ),
        (
            {
                **assignment,
                "action": {
                    **assignment["action"],
                    "data": {
                        "userId": member.id,
                        "roleId": str(auth.get_role_by_name("editor")["id"]),
                    },
                },
            },
            False,
        ),
        (role_permission_action(stage.id, "voice.send", False), False),
        (role_delete_action(stage.id, auth.get_role_by_name("admin")["id"]), False),
    ]:
        await send(packet)
        assert (
            world.transport.last_packet_of_type(actor, AdminActionResultPacket).ok
            is allowed
        )
    auth.set_role_permission("manager", "chat.send", False)
    await send(role_permission_action(stage.id, "chat.send", True))
    assert not world.transport.last_packet_of_type(actor, AdminActionResultPacket).ok
    assert auth.get_role_by_name("stage") is not None


async def test_protected_role_delete_action_is_listed_and_denied_by_server(world):
    auth = world.server.auth_service
    actor = world.join(
        "Admin", user_id=auth.register("rootuser", "password99", role="admin").user.id
    )
    await world.server._handle_message(actor, json.dumps({"type": "admin_roles_list"}))
    catalog = world.transport.last_packet_of_type(actor, AdminRolesListResultPacket)
    admin_role = next(role for role in catalog.roles if role.name == "admin")
    delete_offer = next(row for row in admin_role.editorActions if row.id == "delete")
    assert delete_offer.executor.adapter == "admin.denial"
    assert (
        delete_offer.executor.data["message"]
        == "Admin and user roles cannot be deleted."
    )

    await world.server._handle_message(
        actor,
        json.dumps(
            role_delete_action(admin_role.id, auth.get_role_by_name("user")["id"])
        ),
    )
    denial = world.transport.last_packet_of_type(actor, AdminActionResultPacket)
    assert not denial.ok
    assert denial.message == "Admin and user roles cannot be deleted."


async def test_role_toggle_rejects_a_replayed_editor_value(world):
    auth = world.server.auth_service
    admin = auth.register("rootuser", "password99", role="admin").user
    actor = world.join("Admin", user_id=admin.id)
    stage = auth.create_role("stage")
    for request_id, accepted in [("first", True), ("replay", False)]:
        await world.server._handle_message(
            actor,
            json.dumps(
                role_permission_action(stage["id"], "chat.send", False, request_id)
            ),
        )
        result = world.transport.last_packet_of_type(actor, AdminActionResultPacket)
        assert result.requestId == request_id
        assert result.ok is accepted
        assert result.permissionValue.role == "stage"
        assert result.permissionValue.permission == "chat.send"
        assert result.permissionValue.enabled is True
        assert (
            result.permissionValue.editorAction.executor.action.data["expectedEnabled"]
            == "true"
        )


async def test_role_permission_offer_is_rechecked_after_role_manage_is_revoked(world):
    auth = world.server.auth_service
    auth.create_role("manager")
    auth.set_role_permission("manager", "role.manage", True)
    auth.set_role_permission("manager", "chat.send", True)
    manager = auth.register("manager", "password99", role="manager").user
    actor = world.join("Manager", user_id=manager.id)
    auth.create_role("stage")
    await world.server._handle_message(actor, json.dumps({"type": "admin_roles_list"}))
    catalog = world.transport.last_packet_of_type(actor, AdminRolesListResultPacket)
    offered = next(role for role in catalog.roles if role.name == "stage")
    action = next(
        row for row in offered.editorActions if row.id == "chat.send"
    ).executor.action
    auth.set_role_permission("manager", "role.manage", False)
    await world.server._handle_message(
        actor,
        json.dumps(
            {
                "type": "admin_interaction",
                "requestId": "revoked-role-grant",
                "action": action.model_dump(),
            }
        ),
    )
    result = world.transport.last_packet_of_type(actor, AdminActionResultPacket)
    assert not result.ok and result.requestId == "revoked-role-grant"
    assert "chat.send" not in auth.get_role_by_name("stage")["permissions"]


async def test_role_add_uses_offered_executor_and_validated_packet_value(world):
    auth = world.server.auth_service
    admin = auth.register("rootuser", "password99", role="admin").user
    actor = world.join("Admin", user_id=admin.id)
    await world.server._handle_message(actor, json.dumps({"type": "admin_roles_list"}))
    catalog = world.transport.last_packet_of_type(actor, AdminRolesListResultPacket)
    offered = catalog.roleActions.add.executor.action
    assert offered.id == "admin.role.create" and offered.data == {}
    await world.server._handle_message(
        actor,
        json.dumps(
            {
                "type": "admin_interaction",
                "requestId": "create-role",
                "action": offered.model_dump(),
                "value": "builders",
            }
        ),
    )
    result = world.transport.last_packet_of_type(actor, AdminActionResultPacket)
    assert result.ok and auth.get_role_by_name("builders") is not None


async def test_malformed_role_interaction_values_return_correlated_denials(world):
    auth = world.server.auth_service
    admin = auth.register("rootuser", "password99", role="admin").user
    actor = world.join("Admin", user_id=admin.id)
    stage = auth.create_role("stage")
    for request_id, action, value in [
        ("empty-name", {"id": "admin.role.create", "data": {}}, ""),
        (
            "empty-permission",
            {
                "id": "admin.role.permission",
                "data": {
                    "roleId": str(stage["id"]),
                    "permission": "",
                    "expectedEnabled": "false",
                },
            },
            None,
        ),
    ]:
        await world.server._handle_message(
            actor,
            json.dumps(
                {
                    "type": "admin_interaction",
                    "requestId": request_id,
                    "action": action,
                    "value": value,
                }
            ),
        )
        result = world.transport.last_packet_of_type(actor, AdminActionResultPacket)
        assert not result.ok and result.requestId == request_id
    assert auth.get_role_by_name("") is None
    assert "" not in auth.get_role_by_name("stage")["permissions"]


async def test_last_active_admin_and_delete_confirmation_follow_the_live_roster(world):
    auth = world.server.auth_service
    admin = auth.register("rootuser", "password99", role="admin").user
    auth.register("member", "password99", role="user")
    actor = world.join(
        "Admin", user_id=admin.id, role=admin.role, permissions=set(admin.permissions)
    )
    for action, expected in [
        (None, {"rootuser", "member"}),
        ("ban", {"member"}),
        ("delete_account", {"member"}),
    ]:
        await world.server._handle_message(
            actor, json.dumps(dict(type="admin_users_list", action=action))
        )
        roster = world.transport.last_packet_of_type(actor, AdminUsersListResultPacket)
        assert {u.username for u in roster.users} == expected
        member = next(u for u in roster.users if u.username == "member")
        assert member.label.startswith("member, user, active, last seen ")
        if action == "delete_account":
            assert member.deleteConfirmation.title == "Delete account member?"
            assert [row.id for row in member.deleteConfirmation.choices] == [
                "no",
                "yes",
            ]
        else:
            assert member.deleteConfirmation is None
    await world.server._handle_message(
        actor, json.dumps(dict(type="admin_roles_list", userId=admin.id))
    )
    roles = world.transport.last_packet_of_type(actor, AdminRolesListResultPacket)
    assert [role.name for role in roles.roles] == ["admin"]
    for intent in [
        dict(id="admin.user.ban", data={"userId": admin.id}),
        dict(id="admin.user.delete", data={"userId": admin.id}),
        dict(
            id="admin.user.assign_role",
            data={
                "userId": admin.id,
                "roleId": str(auth.get_role_by_name("user")["id"]),
            },
        ),
    ]:
        await world.server._handle_message(
            actor,
            json.dumps(
                {
                    "type": "admin_interaction",
                    "requestId": "stale-admin",
                    "action": intent,
                }
            ),
        )
        result = world.transport.last_packet_of_type(actor, AdminActionResultPacket)
        assert not result.ok and result.requestId == "stale-admin"


async def test_voice_grant_is_projected_independently_of_role_identity(world):
    auth = world.server.auth_service
    auth.create_role("speaker")
    account = auth.register("speaker", "password99", role="speaker").user
    actor = world.join("Speaker", user_id=account.id)
    for allowed in (False, True, False):
        auth.set_role_permission("speaker", "voice.send", allowed)
        await world.server._send_auth_permissions(actor)
        packet = world.transport.last_packet_of_type(actor, AuthPermissionsPacket)
        assert (
            packet.voiceSendAllowed is allowed
            and "permissions" not in packet.model_dump()
        )
    labels = world.server._build_ui_definitions(actor)["facingLabels"]
    assert [labels[str(i)] for i in range(0, 360, 45)] == [
        "north",
        "northeast",
        "east",
        "southeast",
        "south",
        "southwest",
        "west",
        "northwest",
    ]


@pytest.mark.parametrize(
    ("online", "stamp", "expected"),
    [
        (True, 0, "last seen now"),
        (False, 0, "last seen unknown"),
        (False, 999_999_999, "last seen just now"),
        (False, 1_000_000_000 - 60_000, "last seen 1 minute ago"),
        (False, 1_000_000_000 - 7_200_000, "last seen 2 hours ago"),
        (False, 1_000_000_000 - 259_200_000, "last seen 3 days ago"),
    ],
)
def test_roster_presence_uses_the_server_clock(online, stamp, expected):
    from app.ui_metadata import presence_label

    assert presence_label(online, stamp, 1_000_000_000) == expected


async def test_deleted_account_confirmation_cannot_target_a_reused_username(world):
    auth = world.server.auth_service
    admin = auth.register("rootuser", "password99", role="admin").user
    first = auth.register("member", "password99").user
    actor = world.join("Admin", user_id=admin.id)
    auth.delete_user("member", actor_user_id=admin.id)
    replacement = auth.register("member", "password99").user
    await world.server._handle_message(
        actor,
        json.dumps(
            {
                "type": "admin_interaction",
                "requestId": "old-confirm",
                "action": {"id": "admin.user.delete", "data": {"userId": first.id}},
            }
        ),
    )
    denied = world.transport.last_packet_of_type(actor, AdminActionResultPacket)
    assert not denied.ok and denied.requestId == "old-confirm"
    assert auth.get_user_by_id(replacement.id) is not None


async def test_recreated_role_rejects_the_old_editor(world):
    auth = world.server.auth_service
    admin = auth.register("rootuser", "password99", role="admin").user
    actor = world.join("Admin", user_id=admin.id)
    old = auth.create_role("stage")
    auth.delete_role("stage", "user")
    current = auth.create_role("stage")
    await world.server._handle_message(
        actor,
        json.dumps(
            role_permission_action(old["id"], "voice.send", False, "old-editor")
        ),
    )
    assert not world.transport.last_packet_of_type(actor, AdminActionResultPacket).ok
    assert (
        current["id"] != old["id"]
        and "voice.send" not in auth.get_role_by_name("stage")["permissions"]
    )
