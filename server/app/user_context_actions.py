"""Server-owned user context-menu projections and actions."""

from __future__ import annotations

from collections.abc import Callable

from .client import ClientConnection
from .delivery import Delivery
from .domains.chat import ChatDomain
from .protocol_models.context_actions import (
    ContextActionDescriptor,
    ContextActionPacket,
    ContextActionResultPacket,
    ContextActionsRequest,
    ContextActionsResultPacket,
    ClientActionExecutor,
    InteractionAction,
    InteractionActionExecutor,
)
from .teleport_targets import TeleportTargetRuntime


class UserContextActions:
    """Project and apply current user menu actions against live world state."""

    def __init__(
        self,
        delivery: Delivery,
        teleport: TeleportTargetRuntime,
        chat: ChatDomain,
        has_permission: Callable[[ClientConnection, str], bool],
    ) -> None:
        """Keep authorization and target resolution tied to authoritative services."""
        self.delivery = delivery
        self.teleport = teleport
        self.chat = chat
        self.has_permission = has_permission

    async def project(
        self, actor: ClientConnection, packet: ContextActionsRequest
    ) -> None:
        """Return ordered actions and the current Enter action or denial."""
        actions: list[ContextActionDescriptor] = []
        default_action: str | None = None
        denial: str | None
        target = self.teleport.live_user(packet.targetId)
        if target is None or target is actor:
            denial = "That user is no longer connected."
        else:
            actions.extend(
                [
                    ContextActionDescriptor(
                        id="mute",
                        label="Mute voice for me",
                        tooltip="Turn off this person's voice for you.",
                        executor=ClientActionExecutor(adapter="mute"),
                    ),
                    ContextActionDescriptor(
                        id="unmute",
                        label="Unmute voice for me",
                        tooltip="Turn on this person's voice for you.",
                        executor=ClientActionExecutor(adapter="unmute"),
                    ),
                ]
            )
            denial = self.teleport.user_travel_denial(actor, target)
            if denial is None:
                default_action = "teleport"
                actions.append(
                    ContextActionDescriptor(
                        id=default_action,
                        label="Teleport",
                        tooltip="Travel to this user's location.",
                        executor=InteractionActionExecutor(
                            action=InteractionAction(id=default_action)
                        ),
                    )
                )
            if self.has_permission(actor, "chat.send"):
                recipient, _ = self.chat.private_recipient(actor, packet.targetId)
                if recipient is not None:
                    actions.append(
                        ContextActionDescriptor(
                            id="message",
                            label="Send private message",
                            tooltip="Send a message only to this person.",
                            executor=ClientActionExecutor(adapter="message"),
                        )
                    )
        await self.delivery.send(
            actor,
            ContextActionsResultPacket(
                requestId=packet.requestId,
                targetKind=packet.targetKind,
                targetId=packet.targetId,
                actions=actions,
                defaultActionId=default_action,
                defaultDenial=denial,
            ),
        )

    async def apply(self, actor: ClientConnection, packet: ContextActionPacket) -> None:
        """Revalidate and run only the server-owned opaque teleport action."""
        ok = False
        message = "This context action is no longer available."
        if packet.action.id == "teleport":
            if packet.action.data:
                message = "This context action is invalid."
            else:
                ok, message = await self.teleport.travel_to_user(actor, packet.targetId)
        await self.delivery.send(
            actor,
            ContextActionResultPacket(
                requestId=packet.requestId,
                targetKind=packet.targetKind,
                targetId=packet.targetId,
                ok=ok,
                message=message,
            ),
        )
