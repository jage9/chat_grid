"""Event-driven validity for the connection's currently opened item session."""

from __future__ import annotations

from typing import TYPE_CHECKING
import uuid
from pydantic import TypeAdapter

from .client import ClientConnection, ItemSession
from .item_targets import nearby_items
from .protocol_models.items import (
    ItemRemovePacket,
    ItemSessionClosedPacket,
    ItemSessionKind,
    ItemUpsertPacket,
)
from .protocol_models.player import BroadcastPositionPacket, TeleportTransitionPacket
from .protocol_models.session import (
    AuthPermissionsPacket,
    SessionReplacedPacket,
    WorldRestoredPacket,
)

if TYPE_CHECKING:
    from .item_runtime import ItemRuntime

_SESSION_KIND = TypeAdapter(ItemSessionKind)


class ItemSessions:
    """Track one opened view without scanning unrelated actors or authored items."""

    def __init__(self, runtime: ItemRuntime) -> None:
        """Reuse the existing item validators, note cleanup and transport."""
        self.runtime = runtime

    def error(
        self,
        client: ClientConnection,
        item_id: str,
        requires_proximity: bool = True,
        action_id: str | None = None,
    ) -> str | None:
        """Apply canonical availability to a view and its subsequent actions."""
        item = self.runtime.items.get(item_id)
        if action_id is None and not self.runtime.client_has_permission(
            client, "item.use"
        ):
            return "You are no longer allowed to use items."
        if item is None or item.carrierId not in (None, client.id):
            return "The item is no longer available."
        if requires_proximity and not nearby_items(
            [item], client, on_incline=self.runtime.on_incline(client)
        ):
            return "The item is no longer available here."
        if self.runtime.is_teleporting(client):
            return "The item is unavailable during teleport travel."
        if action_id is not None and not any(
            offer.id == action_id
            for offer in self.runtime.available_actions(client, item)
        ):
            return "This item action is no longer available."
        return None

    async def open(
        self,
        client: ClientConnection,
        item_id: str,
        kind: ItemSessionKind,
        *,
        requires_proximity: bool = True,
        renew: bool = False,
        accepts_interaction: bool = False,
        action_id: str | None = None,
    ) -> str | None:
        """Issue an identity only while available, rechecking after awaited cleanup."""
        _SESSION_KIND.validate_python(kind, strict=True)
        accepts_interaction = accepts_interaction or kind == "interaction"
        current = client.item_session
        if (
            not renew
            and current
            and current.item_id == item_id
            and current.kind == kind
            and current.action_id == action_id
            and self.error(client, item_id, requires_proximity, action_id) is None
        ):
            client.item_session = ItemSession(
                current.id,
                item_id,
                kind,
                requires_proximity,
                accepts_interaction,
                action_id,
            )
            return current.id
        closed = await self.close(client)
        if closed is not None:
            await self.runtime.delivery.send(client, closed)
        if self.error(client, item_id, requires_proximity, action_id) is not None:
            return None
        session = ItemSession(
            uuid.uuid4().hex,
            item_id,
            kind,
            requires_proximity,
            accepts_interaction,
            action_id,
        )
        client.item_session = session
        return session.id

    async def close(
        self,
        client: ClientConnection,
        *,
        expected_id: str | None = None,
        notify: bool = True,
        reason: str = "",
    ) -> ItemSessionClosedPacket | None:
        """Clear identity before awaiting cleanup so reentrant events cannot close it twice."""
        session = client.item_session
        if session is None or (expected_id is not None and session.id != expected_id):
            return None
        client.item_session = None
        client.item_management = None
        await self.runtime.release_item_session(client, session)
        if not notify:
            return None
        return ItemSessionClosedPacket(
            itemId=session.item_id,
            sessionId=session.id,
            kind=session.kind,
            reason=reason,
        )

    async def project(
        self, client: ClientConnection, event: object
    ) -> ItemSessionClosedPacket | None:
        """Recheck only this connection's active item after relevant confirmed events."""
        session = client.item_session
        if session is None:
            return None
        if isinstance(event, (WorldRestoredPacket, SessionReplacedPacket)):
            await self.close(client, notify=False)
            return None
        if isinstance(event, BroadcastPositionPacket):
            if event.id != client.id:
                return None
        elif isinstance(event, ItemUpsertPacket):
            if event.item.id != session.item_id:
                return None
        elif isinstance(event, ItemRemovePacket):
            if event.itemId != session.item_id:
                return None
        elif isinstance(event, TeleportTransitionPacket):
            if event.phase != "start":
                return None
        elif not isinstance(event, AuthPermissionsPacket):
            return None
        error = self.error(
            client, session.item_id, session.requires_proximity, session.action_id
        )
        if error is None:
            return None
        return await self.close(client, expected_id=session.id, reason=error)
