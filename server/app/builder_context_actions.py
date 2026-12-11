"""Server-owned context actions for opening live World Builder entities."""

from __future__ import annotations

from typing import TYPE_CHECKING

from .builder_catalog import builder_menu
from .client import ClientConnection
from .delivery import Delivery
from .protocol_models.context_actions import (
    ClientActionExecutor,
    ContextActionDescriptor,
    ContextActionPacket,
    ContextActionReadout,
    ContextActionResultPacket,
    InteractionAction,
    InteractionActionExecutor,
)
from .landmarks import DoorLandmark, Landmark, LandmarkKind

if TYPE_CHECKING:
    from .server import SignalingServer


class BuilderContextActions:
    """Validate builder entity identity and permission at action application."""

    def __init__(self, delivery: Delivery, server: SignalingServer) -> None:
        """Bind delivery and the live entity services owned by the server."""
        self.delivery = delivery
        self.server = server

    def resolve(self, kind: str, entity_id: str, parent: str = "") -> Landmark | None:
        """Resolve one entity by kind and ID without scanning other entities."""
        if kind == "door":
            wall = self.server.structure_service.structures.get(parent)
            if wall is None:
                return None
            door = next((door for door in wall.doors if door.id == entity_id), None)
            return DoorLandmark(wall, door) if door is not None else None
        if parent:
            return None
        if kind == "platform":
            return self.server.platform_service.platforms.get(entity_id)
        if kind == "region":
            return self.server.region_service.regions.get(entity_id)
        if kind == "ambiance":
            return self.server.ambiance_service.ambiances.get(entity_id)
        if kind == "wall":
            return self.server.structure_service.structures.get(entity_id)
        if kind == "travelator":
            return self.server.travelator_service.travelators.get(entity_id)
        if kind == "incline":
            return self.server.incline_service.inclines.get(entity_id)
        if kind == "elevator":
            return self.server.elevator_service.elevators.get(entity_id)
        return None

    def allowed(self, actor: ClientConnection, kind: str) -> bool:
        """Check current World Builder category access from live permissions."""
        category = "wall" if kind == "door" else kind
        return any(
            row["id"] == category for row in builder_menu(actor.permissions or set())
        )

    async def apply(self, actor: ClientConnection, packet: ContextActionPacket) -> None:
        """Recheck the entity, category grant and opaque offered payload."""
        ok = False
        message = "This context action is no longer available."
        next_action = None
        readout = None
        data = packet.action.data
        kind = data.get("kind", "")
        parent = data.get("parent", "")
        if (
            packet.action.id == "builder.open"
            and len(data) == 2
            and self.allowed(actor, kind)
        ):
            entity = self.resolve(kind, packet.targetId, parent)
            if entity is not None:
                ok = True
                message = ""
                next_action = ClientActionExecutor(
                    adapter="builder.open", data={"kind": kind, "parent": parent}
                )
        elif packet.action.id == "builder.world-issues":
            offer = next(
                (
                    row
                    for row in builder_menu(actor.permissions or set())
                    if row["id"] == packet.targetId
                    and row["executor"]["kind"] == "interaction"
                    and row["executor"]["action"] == packet.action.model_dump()
                ),
                None,
            )
            if offer is not None:
                from .world_readouts import _world_issues

                readout = ContextActionReadout(
                    title=offer["label"],
                    lines=_world_issues(self.server) or ["No world issues found."],
                )
                ok = True
                message = ""
        await self.delivery.send(
            actor,
            ContextActionResultPacket(
                requestId=packet.requestId,
                targetKind=packet.targetKind,
                targetId=packet.targetId,
                ok=ok,
                message=message,
                next=next_action,
                readout=readout,
            ),
        )


def edit_action(kind: LandmarkKind, parent: str = "") -> ContextActionDescriptor:
    """Build the server-authored Edit descriptor for one resolved landmark."""
    label = {
        "platform": "platform",
        "region": "region",
        "ambiance": "ambiance",
        "wall": "wall",
        "door": "door",
        "travelator": "travelator",
        "incline": "incline",
        "elevator": "elevator",
    }[kind]
    return ContextActionDescriptor(
        id="edit",
        label="Edit",
        tooltip=f"Open this {label} in World Builder.",
        executor=InteractionActionExecutor(
            action=InteractionAction(
                id="builder.open", data={"kind": kind, "parent": parent}
            )
        ),
    )
