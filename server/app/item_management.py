"""Server-authored item management views sharing the existing typed operations."""

from __future__ import annotations

from typing import TYPE_CHECKING

from .client import ClientConnection, ItemManagementSession
from .item_stacks import requested_quantity
from .protocol_models.items import (
    ItemDeletePacket,
    ItemDuplicatePacket,
    ItemHandPacket,
    ItemTransferPacket,
    ItemInteractionAction as Action,
    ItemInteractionPacket,
    ItemInteractionResultPacket,
    ItemInteractionRow as Row,
    ItemInteractionView as View,
    WorldItem,
)

if TYPE_CHECKING:
    from .item_runtime import ItemRuntime

PREFIX = "management."
DUPLICATE_OPERATIONS = {"duplicate", "duplicate_linked"}
OPERATIONS = {"delete", "transfer", "hand", *DUPLICATE_OPERATIONS}


class ItemManagement:
    """Bind opaque choices to one operation, source revision and exact session."""

    def __init__(self, runtime: ItemRuntime) -> None:
        """Reuse source permissions, target projections and mutation services."""
        self.runtime = runtime

    @staticmethod
    def owns(action: Action) -> bool:
        """Identify the management namespace without accepting arbitrary commands."""
        return action.id.startswith(PREFIX)

    def _current(
        self, client: ClientConnection, item_id: str, state: ItemManagementSession
    ) -> WorldItem:
        item = self.runtime.items.get(item_id)
        if item is None:
            raise ValueError("The item is no longer available.")
        if (item.version, item.quantity, item.carrierId) != (
            state.version,
            state.quantity,
            state.carrier_id,
        ):
            raise ValueError("Item changed. Review and retry.")
        if error := self.runtime.item_sessions.error(
            client, item_id, False, state.operation
        ):
            raise ValueError(error)
        return item

    def _targets(self, client: ClientConnection, item: WorldItem, operation: str):
        return (
            self.runtime.hand_targets(client, item)
            if operation == "hand"
            else self.runtime.transfer_targets(item)
        )

    def _target(
        self,
        client: ClientConnection,
        item: WorldItem,
        state: ItemManagementSession,
        user_id: str,
    ):
        target = next(
            (
                target
                for target in self._targets(client, item, state.operation)
                if target.userId == user_id
            ),
            None,
        )
        if target is None:
            raise ValueError("That user is no longer available for this action.")
        return target

    def _targets_view(
        self, client: ClientConnection, item: WorldItem, state: ItemManagementSession
    ) -> View:
        targets = self._targets(client, item, state.operation)
        return View(
            id=f"management.{state.operation}.targets",
            kind="list",
            title="Users",
            message="No users available." if not targets else "",
            rows=[
                Row(
                    id=target.userId,
                    label=f"{target.username}, {'online' if target.online else 'offline'}",
                    tooltip="Choose this user.",
                    action=Action(id=PREFIX + "target", data={"target": target.userId}),
                )
                for target in targets
            ],
            back=Action(id=PREFIX + "cancel"),
            requiresProximity=False,
        )

    def _confirm_view(
        self, item: WorldItem, state: ItemManagementSession, target_name: str = ""
    ) -> View:
        prompt = (
            f"Delete {item.title}?"
            if state.operation == "delete"
            else f"Transfer {item.title} to {target_name}?"
        )
        return View(
            id=f"management.{state.operation}.confirm",
            kind="confirm",
            title=prompt,
            submit=Action(
                id=PREFIX + "confirm",
                data={"target": state.target_user_id} if state.target_user_id else {},
            ),
            back=Action(
                id=PREFIX + ("back" if state.operation == "transfer" else "cancel")
            ),
            requiresProximity=False,
        )

    async def _respond(
        self,
        client: ClientConnection,
        packet: ItemInteractionPacket,
        *,
        ok: bool = True,
        message: str = "",
        view: View | None = None,
        close: bool = False,
        record: bool = False,
        session_id: str | None = None,
    ) -> None:
        await self.runtime.delivery.send(
            client,
            ItemInteractionResultPacket(
                type="item_interaction_result",
                itemId=packet.itemId,
                requestId=packet.requestId,
                ok=ok,
                message=message,
                view=view,
                close=close,
                recordMessage=True if record else None,
                sessionId=session_id or packet.sessionId,
            ),
        )

    async def _execute(
        self,
        client: ClientConnection,
        packet: ItemInteractionPacket,
        state: ItemManagementSession,
        quantity: int | None = None,
    ) -> None:
        self._current(client, packet.itemId, state)
        await self.runtime.item_sessions.close(
            client, expected_id=state.session_id, notify=False
        )
        if client.item_session is not None:
            raise ValueError("This interaction has ended.")
        item = self._current(client, packet.itemId, state)
        if state.operation in {"hand", "transfer"}:
            self._target(client, item, state, state.target_user_id or "")
        if not self.runtime.consume_rate_limit(client, "item_changes"):
            raise ValueError("You are changing items too quickly. Please wait.")

        async def reply(_client, ok, _action, message, _item_id=None):
            await self._respond(
                client,
                packet,
                ok=ok,
                message=message,
                close=True,
                record=ok and bool(message),
                session_id=state.session_id,
            )

        if state.operation in DUPLICATE_OPERATIONS:
            await self.runtime._handle_duplicate(
                client,
                ItemDuplicatePacket(type="item_duplicate", itemId=item.id),
                reply=reply,
                linked=state.operation == "duplicate_linked",
            )
        elif state.operation == "delete":
            await self.runtime._handle_delete(
                client,
                ItemDeletePacket(type="item_delete", itemId=item.id),
                reply=reply,
            )
        elif state.operation == "transfer":
            await self.runtime._handle_transfer(
                client,
                ItemTransferPacket(
                    type="item_transfer",
                    itemId=item.id,
                    targetUserId=state.target_user_id or "",
                ),
                reply=reply,
            )
        else:
            await self.runtime._handle_hand(
                client,
                ItemHandPacket(
                    type="item_hand",
                    itemId=item.id,
                    targetUserId=state.target_user_id or "",
                    quantity=quantity or 1,
                ),
                reply=reply,
            )

    async def handle(
        self, client: ClientConnection, packet: ItemInteractionPacket
    ) -> None:
        """Open, navigate or commit only the operation bound to this current session."""
        owned_session: str | None = None
        try:
            if packet.action.id == PREFIX + "open":
                session = client.item_session
                if packet.sessionId is not None and (
                    session is None
                    or session.id != packet.sessionId
                    or session.item_id != packet.itemId
                    or not session.accepts_interaction
                ):
                    raise ValueError("This interaction has ended.")
                operation = packet.action.data.get("action", "")
                item = self.runtime.items.get(packet.itemId)
                if operation not in OPERATIONS or item is None:
                    raise ValueError("This item action is no longer available.")
                if (
                    packet.action.data.get("version"),
                    packet.action.data.get("quantity"),
                ) != (str(item.version), str(item.quantity)):
                    raise ValueError("Item changed. Review and retry.")
                if error := self.runtime.item_sessions.error(
                    client, item.id, False, operation
                ):
                    raise ValueError(error)
                expected = item.version
                expected_quantity = item.quantity
                session_id = await self.runtime.item_sessions.open(
                    client,
                    item.id,
                    "interaction",
                    requires_proximity=False,
                    renew=True,
                    accepts_interaction=True,
                    action_id=operation,
                )
                if session_id is None:
                    raise ValueError("This item action is no longer available.")
                owned_session = session_id
                current = self.runtime.items.get(item.id)
                if current is not item or (item.version, item.quantity) != (
                    expected,
                    expected_quantity,
                ):
                    raise ValueError("Item changed. Review and retry.")
                state = ItemManagementSession(
                    session_id=session_id,
                    operation=operation,
                    version=expected,
                    quantity=item.quantity,
                    carrier_id=item.carrierId,
                    stage="confirm" if operation == "delete" else "targets",
                )
                client.item_management = state
                if operation in DUPLICATE_OPERATIONS:
                    await self._execute(client, packet, state)
                    return
                view = (
                    self._confirm_view(item, state)
                    if operation == "delete"
                    else self._targets_view(client, item, state)
                )
            else:
                stored = client.item_management
                session = client.item_session
                if (
                    stored is None
                    or session is None
                    or packet.sessionId != session.id
                    or stored.session_id != session.id
                    or session.item_id != packet.itemId
                ):
                    raise ValueError("This interaction has ended.")
                state = stored
                owned_session = session.id
                if packet.action.id == PREFIX + "cancel":
                    await self.runtime.item_sessions.close(
                        client, expected_id=session.id, notify=False
                    )
                    await self._respond(client, packet, close=True)
                    return
                item = self._current(client, packet.itemId, state)
                if packet.action.id == PREFIX + "back" and state.operation in {
                    "transfer",
                    "hand",
                }:
                    state.stage = "targets"
                    state.target_user_id = None
                    view = self._targets_view(client, item, state)
                elif packet.action.id == PREFIX + "target" and state.stage == "targets":
                    target = self._target(
                        client, item, state, packet.action.data.get("target", "")
                    )
                    state.target_user_id = target.userId
                    if state.operation == "transfer":
                        state.stage = "confirm"
                        view = self._confirm_view(item, state, target.username)
                    elif item.quantity > 1:
                        state.stage = "quantity"
                        view = View(
                            id="management.hand.quantity",
                            kind="text",
                            title=f"Hand how many of {item.title}? 1 to {item.quantity}.",
                            label="Quantity",
                            value=str(item.quantity),
                            maxLength=16,
                            submitLabel="Hand",
                            submit=Action(
                                id=PREFIX + "quantity", data={"target": target.userId}
                            ),
                            back=Action(id=PREFIX + "back"),
                            requiresProximity=False,
                        )
                    else:
                        await self._execute(client, packet, state, 1)
                        return
                elif (
                    packet.action.id == PREFIX + "quantity"
                    and state.operation == "hand"
                    and state.stage == "quantity"
                ):
                    if packet.action.data.get("target") != state.target_user_id:
                        raise ValueError("This choice has changed. Review and retry.")
                    try:
                        count = requested_quantity(packet.value or "", item.quantity)
                    except ValueError as exc:
                        await self._respond(client, packet, ok=False, message=str(exc))
                        return
                    await self._execute(client, packet, state, count)
                    return
                elif (
                    packet.action.id == PREFIX + "confirm" and state.stage == "confirm"
                ):
                    if (
                        state.operation == "transfer"
                        and packet.action.data.get("target") != state.target_user_id
                    ):
                        raise ValueError("This choice has changed. Review and retry.")
                    await self._execute(client, packet, state)
                    return
                else:
                    raise ValueError("This choice is no longer available.")
            await self._respond(client, packet, view=view, session_id=state.session_id)
        except ValueError as exc:
            session = client.item_session
            if session is not None and session.id == owned_session:
                await self.runtime.item_sessions.close(
                    client, expected_id=session.id, notify=False
                )
            await self._respond(client, packet, ok=False, message=str(exc), close=True)
