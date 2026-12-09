"""Record actual admission, authoring, item and reconnect wire flows for client tests."""

from __future__ import annotations

import json
import re
import secrets
from typing import TYPE_CHECKING, Any, cast

from websockets.asyncio.server import ServerConnection
from app.client import ClientConnection
from app.delivery import RecordingTransport
from app.models import AuthResultPacket, ItemActionResultPacket, WelcomePacket
from tools.wire_json import rows_json

if TYPE_CHECKING:
    from app.server import SignalingServer


def require(condition: object, message: str) -> None:
    """Fail generation explicitly if a real workflow no longer completes."""
    if not condition:
        raise RuntimeError(message)


async def serialized_session(
    server: SignalingServer, transport: RecordingTransport
) -> str:
    """Exercise real JSON handlers; redact generated identities, timestamps and tokens."""
    password = secrets.token_urlsafe(24)
    server.auth_service.register("contract_builder", password, role="admin")
    actor = ClientConnection(
        cast(ServerConnection, object()), "contract-session", nickname="Contract"
    )
    rows: list[dict] = []
    aliases: dict[str, str] = {}

    def canonical(value: Any, key: str = "") -> Any:
        if key in {"sessionToken", "reconnectToken"}:
            return "redacted-token"
        if key in {"createdAt", "updatedAt", "lastSeenAt"} and isinstance(
            value, (int, float)
        ):
            return 1
        if key in {"createdAt", "updatedAt", "lastSeenAt"} and isinstance(value, str):
            return "Contract timestamp"
        if key in {
            "serverVersion",
            "clientVersion",
            "minClientVersion",
            "expectedClientRevision",
        }:
            return "contract-build"
        if isinstance(value, dict):
            if (
                value.get("id") in {"createdAt", "updatedAt", "lastSeenAt"}
                and "displayValue" in value
            ):
                value = {**value, "displayValue": "Contract timestamp"}
            return {name: canonical(entry, name) for name, entry in value.items()}
        if isinstance(value, list):
            return [canonical(entry) for entry in value]
        if isinstance(value, str):
            if key == "sortKey":
                prefix, encoded = value.rsplit("!", 1)
                return (
                    prefix
                    + "!"
                    + canonical(bytes.fromhex(encoded).decode()).encode().hex()
                )

            def identity(match: re.Match) -> str:
                return aliases.setdefault(match[0], f"identity-{len(aliases) + 1}")

            return re.sub(
                r"\b(?:[0-9a-f]{8}-[0-9a-f-]{27}|[0-9a-f]{32,64})\b", identity, value
            )
        return value

    def capture(scenario: str) -> None:
        for client, packet in transport.all_deliveries():
            raw = (
                packet.model_dump(mode="json", exclude_none=True)
                if hasattr(packet, "model_dump")
                else packet
            )
            rows.append(
                {"scenario": scenario, "recipient": client.id, "packet": canonical(raw)}
            )
        transport.clear()

    async def send(client: ClientConnection, **packet: Any) -> None:
        await server._handle_message(client, json.dumps(packet))

    await send(actor, type="auth_login", username="contract_builder", password=password)
    require(
        actor.authenticated and not actor.world_ready,
        "Authentication must precede admission",
    )
    auth = transport.last_packet_of_type(actor, AuthResultPacket)
    reconnect_token = auth.reconnectToken
    capture("authentication-preflight")
    await send(actor, type="welcome_ready")
    require(
        transport.last_packet_of_type(actor, WelcomePacket).items is not None,
        "Admission must include the world",
    )
    capture("world-admission")
    await send(actor, type="item_add", itemType="widget", preset="sign")
    created = transport.last_packet_of_type(actor, ItemActionResultPacket)
    require(created.ok, created.message)
    item = next(iter(server.items.values()))
    capture("item-create")
    await send(
        actor,
        type="item_update",
        itemId=item.id,
        requestId="edit-sign",
        fieldEdit={
            "field": "title",
            "operation": "set",
            "value": "Contract sign",
            "expectedVersion": item.version,
        },
    )
    edited = transport.last_packet_of_type(actor, ItemActionResultPacket)
    require(edited.ok, edited.message)
    capture("item-field-edit")
    await send(actor, type="region_add", requestId="create-region")
    require(server.region_service.regions, "Builder creation must succeed")
    capture("builder-create")
    granted = actor.permissions
    actor.permissions = set()
    await send(actor, type="item_delete", itemId=item.id)
    require(
        not transport.last_packet_of_type(actor, ItemActionResultPacket).ok,
        "Revoked permission must deny deletion",
    )
    require(item.id in server.items, "Denied deletion must leave state intact")
    capture("revoked-permission")
    actor.permissions = granted
    await server._disconnect_client(actor)
    capture("disconnect")
    reconnect = ClientConnection(
        cast(ServerConnection, object()), "contract-reconnect", nickname="Contract"
    )
    await send(reconnect, type="auth_reconnect", reconnectToken=reconnect_token)
    require(
        reconnect.authenticated and not reconnect.world_ready,
        "Reconnect must wait for admission",
    )
    capture("reconnect-preflight")
    await send(reconnect, type="welcome_ready")
    require(reconnect.world_ready, "Reconnect must reach admission")
    capture("reconnect-admission")
    await server._disconnect_client(reconnect)
    await server.item_runtime.shutdown()
    return rows_json(rows)
