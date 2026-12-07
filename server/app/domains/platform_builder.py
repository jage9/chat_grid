"""Platform geometry commits, occupied support validation and relocation."""

from __future__ import annotations

from .. import rectangle_editor
from ..client import ClientConnection, RateLimitName
from ..platform_service import PlatformError, PlatformService
from ..structure_service import StructureService
from ..acoustic_zones import client_position_packet
from ..protocol_models.builder import (
    PlatformAddPacket,
    PlatformNewPacket,
    PlatformUpdatePacket,
    PlatformDeletePacket,
    PlatformUpsertPacket,
    PlatformRemovePacket,
    PlatformActionResultPacket,
)
from ..packet_handlers import PacketHandlers
from .builder_services import BuilderServices


class PlatformBuilder:
    """Own platform edits and reconcile affected players/items through explicit services."""

    def __init__(self, services: BuilderServices) -> None:
        self.services = services

    def register(self, handlers: PacketHandlers) -> None:
        """Register platform requests with the common builder mutation boundary."""
        handlers.register(PlatformNewPacket, self.handle, owner="platforms")
        handlers.register(PlatformAddPacket, self.handle, owner="platforms")
        handlers.register(PlatformUpdatePacket, self.handle, owner="platforms")
        handlers.register(PlatformDeletePacket, self.handle, owner="platforms")

    async def handle(
        self,
        client: ClientConnection,
        packet: PlatformNewPacket
        | PlatformAddPacket
        | PlatformUpdatePacket
        | PlatformDeletePacket,
    ) -> None:
        """Apply permission-gated geometry changes after complete support validation."""
        if not self.services.can_edit(client, "world.platform.edit"):
            await self.services.delivery.send(
                client,
                PlatformActionResultPacket(
                    type="platform_action_result",
                    requestId=packet.requestId,
                    ok=False,
                    message="Not authorized to edit platforms.",
                ),
            )
            return
        if isinstance(packet, PlatformNewPacket):
            draft, fields = rectangle_editor.new_platform_draft(
                self.services, client.x, client.y, client.z
            )
            await self.services.delivery.send(
                client,
                PlatformActionResultPacket(
                    type="platform_action_result",
                    requestId=packet.requestId,
                    ok=True,
                    message="",
                    draft=draft,
                    fields=fields,
                ),
            )
            return
        budget: RateLimitName = (
            "item_updates"
            if isinstance(packet, PlatformUpdatePacket)
            else "item_changes"
        )
        if not self.services.consume(client, budget):
            await self.services.delivery.send(
                client,
                PlatformActionResultPacket(
                    type="platform_action_result",
                    requestId=packet.requestId,
                    ok=False,
                    message="You are changing platforms too quickly. Please wait a moment.",
                ),
            )
            return
        try:
            values = packet.model_dump(
                exclude_none=True,
                exclude={
                    "type",
                    "platformId",
                    "requestId",
                    "field",
                    "value",
                    "operation",
                    "expectedRevision",
                },
            )
            platform_id = getattr(packet, "platformId", None)
            removed = isinstance(packet, PlatformDeletePacket)
            previous = self.services.platform_service.platforms.get(platform_id or "")
            if isinstance(packet, PlatformUpdatePacket):
                if packet.field is None:
                    raise ValueError("Use the current platform property editor.")
                if previous is None:
                    raise ValueError("Platform not found.")
                values = rectangle_editor.set_field(
                    self.services,
                    previous,
                    packet.field,
                    packet.value,
                    packet.expectedRevision,
                    packet.operation,
                )
            elif isinstance(packet, PlatformDeletePacket):
                if previous is None:
                    raise ValueError("Platform not found.")
                rectangle_editor.check_revision(previous, packet.expectedRevision)
            relocate_players = previous is not None and (
                removed or values.get("z", previous.z) == previous.z
            )
            platform = self.services.platform_service.mutate(
                platform_id,
                values,
                delete=removed,
                validate_world=lambda geometry: self.validate_world(
                    geometry, relocate_players=relocate_players
                ),
            )
            relocated = []
            removed_support = previous is not None and (
                removed
                or platform.z != previous.z
                or platform.startX > previous.startX
                or platform.startY > previous.startY
                or platform.endX < previous.endX
                or platform.endY < previous.endY
            )
            retained_players = [
                occupant
                for occupant in self.services.clients()
                if removed_support
                and previous is not None
                and self.services.incline_service.position(occupant) is None
                and previous.contains(occupant.x, occupant.y, occupant.z)
                and self.services.platform_service.contains(
                    occupant.x, occupant.y, occupant.z
                )
            ]
            if not removed:
                for occupant in self.services.clients():
                    if not platform.contains(occupant.x, occupant.y, occupant.z):
                        continue
                    riding = self.services.incline_service.position(occupant)
                    if (
                        riding
                        and riding[1] in (0, riding[0].length)
                        and riding[0].is_whole_step(riding[1])
                    ):
                        occupant.landed_from_incline_id = riding[0].id
                        occupant.incline_id = None
                        occupant.incline_progress = None
                        self.services.persist_position(occupant)
                        retained_players.append(occupant)
            if previous is not None and relocate_players:
                destination = self.services.platform_service.spawn()
                for occupant in self.services.clients():
                    if (
                        occupant.elevator_id is None
                        and self.services.incline_service.position(occupant) is None
                        and previous.contains(occupant.x, occupant.y, occupant.z)
                        and (
                            removed
                            or not platform.contains(occupant.x, occupant.y, occupant.z)
                        )
                    ):
                        occupant.x, occupant.y, occupant.z = destination
                        self.services.persist_position(occupant)
                        relocated.append(occupant)
            if removed_support:
                for occupant in self.services.clients():
                    if (
                        self.services.incline_service.position(occupant) is not None
                        and self.services.incline_service.nearest_endpoint(occupant)
                        is None
                    ):
                        occupant.x, occupant.y, occupant.z = (
                            self.services.platform_service.spawn()
                        )
                        occupant.incline_id = None
                        occupant.incline_progress = None
                        self.services.persist_position(occupant)
                        relocated.append(occupant)
            self.services.save()
            broadcast = (
                PlatformRemovePacket(type="platform_remove", platformId=platform.id)
                if removed
                else PlatformUpsertPacket(
                    type="platform_upsert",
                    platform=rectangle_editor.public_entity(self.services, platform),
                )
            )
            positions = {
                occupant.id: client_position_packet(occupant)
                for occupant in (*retained_players, *relocated)
            }
            for position in positions.values():
                self.services.delivery.prepare(position)

            def current_position(occupant):
                current = client_position_packet(occupant)
                prepared = positions[occupant.id]
                return prepared if prepared == current else current

            await self.services.delivery.broadcast(broadcast)
            # A client may cancel list travel after this geometry change even
            # when its authoritative standing cell still exists.
            for occupant in retained_players:
                await self.services.delivery.send(occupant, current_position(occupant))
            for occupant in relocated:
                await self.services.delivery.broadcast(current_position(occupant))
                await self.services.sync_carried(occupant)
            message = (
                f"Deleted {platform.name}."
                if removed
                else f"Added {platform.name}."
                if platform_id is None
                else rectangle_editor.accepted_field_value(
                    self.services, platform, packet.field, values.get(packet.field)
                )
                if isinstance(packet, PlatformUpdatePacket) and packet.field is not None
                else ""
            )
            await self.services.delivery.send(
                client,
                PlatformActionResultPacket(
                    type="platform_action_result",
                    requestId=packet.requestId,
                    ok=True,
                    message=message,
                    platformId=platform.id,
                ),
            )
        except (ValueError, TypeError) as exc:
            current = self.services.platform_service.platforms.get(
                getattr(packet, "platformId", "")
            )
            if current is not None:
                await self.services.delivery.send(
                    client,
                    PlatformUpsertPacket(
                        type="platform_upsert",
                        platform=rectangle_editor.public_entity(self.services, current),
                    ),
                )
            await self.services.delivery.send(
                client,
                PlatformActionResultPacket(
                    type="platform_action_result",
                    requestId=packet.requestId,
                    ok=False,
                    message=str(exc),
                    platformId=getattr(packet, "platformId", None),
                ),
            )
        return

    def validate_world(
        self, geometry: PlatformService, *, relocate_players: bool
    ) -> None:
        """Reject geometry changes that remove required standing or authored support."""
        if not relocate_players and not geometry.contains(
            *self.services.platform_service.spawn()
        ):
            raise PlatformError("The world's spawn needs platform support.")
        for client in self.services.clients():
            if (
                not relocate_players
                and client.elevator_id is None
                and self.services.incline_service.position(client) is None
                and not geometry.contains(client.x, client.y, client.z)
            ):
                raise PlatformError(
                    f"{client.nickname} is standing on the affected platform."
                )
        for item in self.services.items().values():
            if self.services.validate_item_placement(item, geometry):
                continue
            end_x = getattr(item, "endX", None)
            end_y = getattr(item, "endY", None)
            width = (item.x if end_x is None else end_x) - item.x + 1
            depth = (item.y if end_y is None else end_y) - item.y + 1
            if item.carrierId:
                rest_x, rest_y, rest_z = self.services.resting_positions().get(
                    item.id, (item.x, item.y, item.z)
                )
                if not geometry.covers_rectangle(
                    rest_x, rest_y, rest_x + width - 1, rest_y + depth - 1, rest_z
                ):
                    raise PlatformError(
                        f"{item.title}'s saved resting location needs platform support."
                    )
                continue
            if not geometry.covers_rectangle(
                item.x, item.y, item.x + width - 1, item.y + depth - 1, item.z
            ):
                raise PlatformError(f"{item.title} needs platform support.")
        staged = StructureService(
            state_file=None,
            grid_size=self.services.grid_size,
            presets=self.services.structure_service.presets,
            geometry=geometry,
        )
        staged.restore_state(self.services.structure_service.dump_state())
        for belt in self.services.travelator_service.travelators.values():
            if not geometry.covers_rectangle(
                min(belt.startX, belt.endX),
                min(belt.startY, belt.endY),
                max(belt.startX, belt.endX),
                max(belt.startY, belt.endY),
                belt.floorZ,
            ):
                raise PlatformError(f"{belt.name} needs platform support.")
        if self.services.active_teleports():
            raise PlatformError(
                "Wait for active teleports to finish before editing platforms."
            )
