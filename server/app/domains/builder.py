"""World Builder request ownership, geometry commits and placement reconciliation."""

from __future__ import annotations

from typing import Literal
from collections.abc import Callable
from dataclasses import dataclass
from ..protocol_models.common import BasePacket
from .. import (
    builder_authoring,
    builder_list,
    rectangle_editor,
    entity_authoring,
    travelator_authoring,
    elevator_authoring,
    incline_authoring,
)
from ..ambiance_service import AmbianceError
from ..client import ClientConnection, RateLimitName
from ..incline_service import InclineError
from ..region_service import RegionError
from ..channel_service import ChannelError
from .. import channel_editor
from ..protocol_models.spaces import AudioChannel
from ..structure_service import StructureError
from ..travelator_service import TravelatorError
from ..packet_handlers import PacketHandlers
from .builder_services import BuilderServices
from .platform_builder import PlatformBuilder
from ..protocol_models.builder import (
    ElevatorAuthoringPacket,
    ElevatorDeletePacket,
    TravelatorAddPacket,
    TravelatorUpdatePacket,
    TravelatorDeletePacket,
    TravelatorUpsertPacket,
    TravelatorActionResultPacket,
)
from ..protocol_models.spaces import Incline
from ..protocol_models.builder import (
    ChannelActionResultPacket,
    ChannelAddPacket,
    ChannelDeletePacket,
    ChannelRemovePacket,
    ChannelUpdatePacket,
    ChannelUpsertPacket,
    RegionActionResultPacket,
    RegionAddPacket,
    RegionUpdatePacket,
    RegionResizePacket,
    RegionSlidePacket,
    RegionDeletePacket,
    RegionUpsertPacket,
    RegionRemovePacket,
    AmbianceActionResultPacket,
    AmbianceAddPacket,
    AmbianceDeletePacket,
    AmbianceRemovePacket,
    AmbianceResizePacket,
    AmbianceSlidePacket,
    AmbianceUpdatePacket,
    AmbianceUpsertPacket,
    StructureActionResultPacket,
    StructureAddWallPacket,
    StructureDeletePacket,
    StructureRemovePacket,
    StructureResizeWallPacket,
    StructureRotateWallPacket,
    StructureSlideWallPacket,
    StructureUpdateWallPacket,
    StructureUpsertPacket,
)
from ..protocol_models.builder import (
    BuilderAuthoringPacket,
    DoorActionPacket,
    DoorActionResultPacket,
    TravelatorAuthoringPacket,
    InclineAuthoringPacket,
    InclineDeletePacket,
)

RegionActionName = Literal["add", "update", "resize", "slide", "delete"]
AmbianceActionName = Literal["add", "update", "resize", "slide", "delete"]


@dataclass(frozen=True)
class _Change:
    """A validated store mutation and the public event acknowledging its result."""

    entity_id: str
    message: str
    event: BasePacket


class BuilderDomain:
    """Own authored geometry and reconcile accepted changes through explicit services."""

    def __init__(self, services: BuilderServices) -> None:
        self.services = services
        self.platforms = PlatformBuilder(services)
        self.travelator_kind = travelator_authoring.authored_kind(
            services.travelator_service
        )
        self.elevator_kind = elevator_authoring.authored_kind(
            services.elevator_service,
            guard=services.elevator_runtime.guard,
            public=services.elevator_runtime.public,
            check_sound=lambda reference: services.sound_library.validate_ambiance(
                reference, "elevator"
            ),
            sound_name=services.sound_library.display_name,
            # The most specific named region here, or blank for the floor's name.
            place_name=lambda x, y, z: next(
                (r.name for r in services.region_service.at_position(x, y, z)), ""
            ),
        )
        self.incline_kind = incline_authoring.authored_kind(
            services.incline_service, guard=self.guard_ridden_incline
        )

    def register(self, handlers: PacketHandlers) -> None:
        """Declare the builder domain's exact requests behind the common world gate."""
        self.platforms.register(handlers)
        handlers.register(
            StructureAddWallPacket, self._handle_structure_packet, owner="builder"
        )
        handlers.register(
            StructureResizeWallPacket, self._handle_structure_packet, owner="builder"
        )
        handlers.register(
            StructureSlideWallPacket, self._handle_structure_packet, owner="builder"
        )
        handlers.register(
            StructureRotateWallPacket, self._handle_structure_packet, owner="builder"
        )
        handlers.register(
            StructureUpdateWallPacket, self._handle_structure_packet, owner="builder"
        )
        handlers.register(
            StructureDeletePacket, self._handle_structure_packet, owner="builder"
        )
        handlers.register(
            AmbianceAddPacket, self._handle_ambiance_packet, owner="builder"
        )
        handlers.register(
            AmbianceUpdatePacket, self._handle_ambiance_packet, owner="builder"
        )
        handlers.register(
            AmbianceResizePacket, self._handle_ambiance_packet, owner="builder"
        )
        handlers.register(
            AmbianceSlidePacket, self._handle_ambiance_packet, owner="builder"
        )
        handlers.register(
            AmbianceDeletePacket, self._handle_ambiance_packet, owner="builder"
        )
        handlers.register(
            ChannelAddPacket, self._handle_channel_packet, owner="builder"
        )
        handlers.register(
            ChannelUpdatePacket, self._handle_channel_packet, owner="builder"
        )
        handlers.register(
            ChannelDeletePacket, self._handle_channel_packet, owner="builder"
        )
        handlers.register(RegionAddPacket, self._handle_region_packet, owner="builder")
        handlers.register(
            RegionUpdatePacket, self._handle_region_packet, owner="builder"
        )
        handlers.register(
            RegionResizePacket, self._handle_region_packet, owner="builder"
        )
        handlers.register(
            RegionSlidePacket, self._handle_region_packet, owner="builder"
        )
        handlers.register(
            RegionDeletePacket, self._handle_region_packet, owner="builder"
        )
        handlers.register(
            TravelatorAddPacket, self._handle_travelator_packet, owner="builder"
        )
        handlers.register(
            TravelatorUpdatePacket, self._handle_travelator_packet, owner="builder"
        )
        handlers.register(
            TravelatorDeletePacket, self._handle_travelator_packet, owner="builder"
        )
        handlers.register(BuilderAuthoringPacket, self._author, owner="builder")
        handlers.register(DoorActionPacket, self._door, owner="builder")
        handlers.register(
            TravelatorAuthoringPacket, self._travelator_authoring, owner="builder"
        )
        handlers.register(
            InclineAuthoringPacket, self._incline_authoring, owner="builder"
        )
        handlers.register(InclineDeletePacket, self._incline_delete, owner="builder")
        handlers.register(
            ElevatorAuthoringPacket, self._elevator_authoring, owner="builder"
        )
        handlers.register(ElevatorDeletePacket, self._elevator_delete, owner="builder")

    async def _author(
        self, client: ClientConnection, packet: BuilderAuthoringPacket
    ) -> None:
        await builder_authoring.handle(self.services, client, packet)

    async def _travelator_authoring(
        self, client: ClientConnection, packet: TravelatorAuthoringPacket
    ) -> None:
        await entity_authoring.handle(
            self.services, client, self.travelator_kind, packet, packet.travelatorId
        )

    async def _incline_authoring(
        self, client: ClientConnection, packet: InclineAuthoringPacket
    ) -> None:
        await entity_authoring.handle(
            self.services, client, self.incline_kind, packet, packet.inclineId
        )

    async def _elevator_authoring(
        self, client: ClientConnection, packet: ElevatorAuthoringPacket
    ) -> None:
        await entity_authoring.handle(
            self.services, client, self.elevator_kind, packet, packet.elevatorId
        )

    async def _elevator_delete(
        self, client: ClientConnection, packet: ElevatorDeletePacket
    ) -> None:
        await entity_authoring.delete(
            self.services,
            client,
            self.elevator_kind,
            entity_id=packet.elevatorId,
            expected_revision=packet.expectedRevision,
            request_id=packet.requestId,
        )
        if packet.elevatorId not in self.services.elevator_service.elevators:
            await self.services.elevator_runtime.removed(packet.elevatorId)

    async def _incline_delete(
        self, client: ClientConnection, packet: InclineDeletePacket
    ) -> None:
        await entity_authoring.delete(
            self.services,
            client,
            self.incline_kind,
            entity_id=packet.inclineId,
            expected_revision=packet.expectedRevision,
            request_id=packet.requestId,
        )

    async def _door(self, client: ClientConnection, packet: DoorActionPacket) -> None:
        try:
            if packet.action not in {
                "interact",
                "remove",
                "keypad_digit",
                "keypad_submit",
                "keypad_cancel",
            }:
                raise StructureError(
                    "Use the current door controls or property editor."
                )
            if packet.action in {"interact", "remove"} and packet.revision is None:
                raise StructureError("Door changed. Review and retry.")
            if not self.services.consume(client, "item_updates"):
                raise StructureError("You are changing doors too quickly. Please wait.")
            result = await self.services.door_runtime.handle(
                client,
                packet,
                can_edit=lambda: self.services.can_edit(client, "world.structure.edit"),
            )
        except StructureError as exc:
            result = DoorActionResultPacket(
                type="door_action_result",
                ok=False,
                action=packet.action,
                message=str(exc),
                structureId=packet.structureId,
                doorId=packet.doorId,
                requestId=packet.requestId,
                keypadSessionId=packet.keypadSessionId,
            )
        await self.services.delivery.send(client, result)

    async def _apply_change(
        self,
        client: ClientConnection,
        *,
        denied: str,
        prepare: Callable[[], _Change],
        reply: Callable[[bool, str, str | None], BasePacket],
        errors: tuple[type[Exception], ...],
        refresh: Callable[[], BasePacket | None] | None = None,
    ) -> None:
        """Share authorization, failure refresh, save, publication and correlation.

        Store-specific callbacks retain geometry and revision validation. A denial
        publishes neither a mutation event nor a save request.
        """
        if not self.services.can_edit(client, "world.structure.edit"):
            await self.services.delivery.send(client, reply(False, denied, None))
            return
        try:
            change = prepare()
        except errors as exc:
            current = refresh() if refresh is not None else None
            if current is not None:
                await self.services.delivery.send(client, current)
            await self.services.delivery.send(client, reply(False, str(exc), None))
            return
        self.services.save()
        await self.services.delivery.broadcast(change.event)
        await self.services.delivery.send(
            client, reply(True, change.message, change.entity_id)
        )

    async def _handle_structure_packet(
        self,
        client: ClientConnection,
        packet: StructureAddWallPacket
        | StructureResizeWallPacket
        | StructureSlideWallPacket
        | StructureRotateWallPacket
        | StructureUpdateWallPacket
        | StructureDeletePacket,
    ) -> None:
        """Handle permission-gated live World Builder mutations."""

        action: Literal["add", "resize", "slide", "rotate", "update", "delete"] = (
            "add"
            if isinstance(packet, StructureAddWallPacket)
            else "resize"
            if isinstance(packet, StructureResizeWallPacket)
            else "slide"
            if isinstance(packet, StructureSlideWallPacket)
            else "rotate"
            if isinstance(packet, StructureRotateWallPacket)
            else "update"
            if isinstance(packet, StructureUpdateWallPacket)
            else "delete"
        )

        def prepare() -> _Change:
            service = self.services.structure_service
            if isinstance(packet, StructureAddWallPacket):
                wall = service.add_wall(
                    client, preset_id=packet.preset, direction=packet.direction
                )
                event = StructureUpsertPacket(
                    type="structure_upsert",
                    structure=builder_list.public_wall(service, wall),
                )
                return _Change(wall.id, f"Added {wall.title}.", event)
            if not isinstance(packet, StructureDeletePacket):
                raise StructureError("Use the current wall property editor.")
            current = service.structures.get(packet.structureId)
            if current is None:
                raise StructureError("Wall not found.")
            if packet.expectedRevision != builder_authoring.revision(current):
                raise StructureError("Wall changed. Review and retry.")
            removed = service.remove(current.id)
            return _Change(
                removed.id,
                f"Deleted {removed.title}.",
                StructureRemovePacket(type="structure_remove", structureId=removed.id),
            )

        await self._apply_change(
            client,
            denied="Not authorized to edit world structures.",
            prepare=prepare,
            reply=lambda ok, message, key: StructureActionResultPacket(
                type="structure_action_result",
                requestId=packet.requestId,
                action=action,
                ok=ok,
                message=message,
                structureId=key,
            ),
            errors=(StructureError,),
        )

    async def _handle_ambiance_packet(
        self,
        client: ClientConnection,
        packet: AmbianceAddPacket
        | AmbianceUpdatePacket
        | AmbianceResizePacket
        | AmbianceSlidePacket
        | AmbianceDeletePacket,
    ) -> None:
        """Handle permission-gated live ambiance region mutations."""

        action: AmbianceActionName = (
            "add"
            if isinstance(packet, AmbianceAddPacket)
            else "update"
            if isinstance(packet, AmbianceUpdatePacket)
            else "resize"
            if isinstance(packet, AmbianceResizePacket)
            else "slide"
            if isinstance(packet, AmbianceSlidePacket)
            else "delete"
        )

        def prepare() -> _Change:
            service = self.services.ambiance_service
            if isinstance(packet, AmbianceAddPacket):
                ambiance = service.add_ambiance(client)
                return _Change(
                    ambiance.id,
                    f"Added {ambiance.name}.",
                    AmbianceUpsertPacket(
                        type="ambiance_upsert",
                        ambiance=builder_list.with_list_entry(ambiance),
                    ),
                )
            if not isinstance(packet, AmbianceDeletePacket):
                raise AmbianceError("Use the current ambiance property editor.")
            current = service.ambiances.get(packet.ambianceId)
            if current is None:
                raise AmbianceError("Ambiance not found.")
            if packet.expectedRevision != builder_authoring.revision(current):
                raise AmbianceError("Ambiance changed. Review and retry.")
            removed = service.remove(current.id)
            return _Change(
                removed.id,
                f"Deleted {removed.name}.",
                AmbianceRemovePacket(type="ambiance_remove", ambianceId=removed.id),
            )

        await self._apply_change(
            client,
            denied="Not authorized to edit world ambiances.",
            prepare=prepare,
            reply=lambda ok, message, key: AmbianceActionResultPacket(
                type="ambiance_action_result",
                requestId=packet.requestId,
                action=action,
                ok=ok,
                message=message,
                ambianceId=key,
            ),
            errors=(AmbianceError,),
        )

    async def _handle_region_packet(
        self,
        client: ClientConnection,
        packet: RegionAddPacket
        | RegionUpdatePacket
        | RegionResizePacket
        | RegionSlidePacket
        | RegionDeletePacket,
    ) -> None:
        """Handle permission-gated live named region mutations."""

        action: RegionActionName = (
            "add"
            if isinstance(packet, RegionAddPacket)
            else "update"
            if isinstance(packet, RegionUpdatePacket)
            else "resize"
            if isinstance(packet, RegionResizePacket)
            else "slide"
            if isinstance(packet, RegionSlidePacket)
            else "delete"
        )

        def prepare() -> _Change:
            service = self.services.region_service
            if isinstance(packet, RegionAddPacket):
                region = service.add_region(client)
                message = f"Added {region.name}."
            elif isinstance(packet, RegionUpdatePacket) and packet.field is not None:
                current = service.regions.get(packet.regionId)
                if current is None:
                    raise RegionError("Region not found.")
                values = rectangle_editor.set_field(
                    self.services,
                    current,
                    packet.field,
                    packet.value,
                    packet.expectedRevision,
                    packet.operation,
                )
                region = service.update_properties(packet.regionId, values)
                row = next(
                    row
                    for row in rectangle_editor.project(self.services, region).fields
                    if row["id"] == packet.field
                )
                message = str(row.get("displayValue", row.get("value", "")))
            elif isinstance(packet, RegionDeletePacket):
                current = service.regions.get(packet.regionId)
                if current is None:
                    raise RegionError("Region not found.")
                rectangle_editor.check_revision(current, packet.expectedRevision)
                region = service.remove(current.id)
                return _Change(
                    region.id,
                    f"Deleted {region.name}.",
                    RegionRemovePacket(type="region_remove", regionId=region.id),
                )
            else:
                raise RegionError("Use the current region property editor.")
            return _Change(
                region.id,
                message,
                RegionUpsertPacket(
                    type="region_upsert",
                    region=rectangle_editor.public_entity(self.services, region),
                ),
            )

        def refresh() -> BasePacket | None:
            current = self.services.region_service.regions.get(
                getattr(packet, "regionId", "")
            )
            return (
                RegionUpsertPacket(
                    type="region_upsert",
                    region=rectangle_editor.public_entity(self.services, current),
                )
                if current is not None
                else None
            )

        await self._apply_change(
            client,
            denied="Not authorized to edit world regions.",
            prepare=prepare,
            reply=lambda ok, message, key: RegionActionResultPacket(
                type="region_action_result",
                requestId=packet.requestId,
                action=action,
                ok=ok,
                message=message,
                regionId=key,
            ),
            errors=(ValueError, TypeError),
            refresh=refresh,
        )

    async def _handle_channel_packet(
        self,
        client: ClientConnection,
        packet: ChannelAddPacket | ChannelUpdatePacket | ChannelDeletePacket,
    ) -> None:
        """Handle permission-gated audio channel edits."""
        action: Literal["add", "update", "delete"] = (
            "add"
            if isinstance(packet, ChannelAddPacket)
            else "update"
            if isinstance(packet, ChannelUpdatePacket)
            else "delete"
        )
        service = self.services.channel_service

        def upsert(channel: AudioChannel) -> ChannelUpsertPacket:
            return ChannelUpsertPacket(
                type="channel_upsert",
                channel=channel_editor.public_entity(self.services, channel),
            )

        def prepare() -> _Change:
            if isinstance(packet, ChannelAddPacket):
                channel = service.add()
                return _Change(channel.id, f"Added {channel.name}.", upsert(channel))
            current = service.get(packet.channelId)
            if isinstance(packet, ChannelDeletePacket):
                channel_editor.check_revision(current, packet.expectedRevision)
                removed = service.remove(current.id)
                return _Change(
                    removed.id,
                    f"Deleted {removed.name}.",
                    ChannelRemovePacket(type="channel_remove", channelId=removed.id),
                )
            values = channel_editor.set_field(
                self.services,
                current,
                packet.field,
                packet.value,
                packet.expectedRevision,
                packet.operation,
            )
            channel = service.update_properties(current.id, values)
            return _Change(
                channel.id,
                channel_editor.accepted_value(self.services, channel, packet.field),
                upsert(channel),
            )

        def refresh() -> BasePacket | None:
            current = service.find(getattr(packet, "channelId", None))
            return upsert(current) if current is not None else None

        await self._apply_change(
            client,
            denied="Not authorized to edit audio channels.",
            prepare=prepare,
            reply=lambda ok, message, key: ChannelActionResultPacket(
                type="channel_action_result",
                requestId=packet.requestId,
                action=action,
                ok=ok,
                message=message,
                channelId=key,
            ),
            errors=(ChannelError,),
            refresh=refresh,
        )

    async def _handle_travelator_packet(
        self,
        client: ClientConnection,
        packet: TravelatorAddPacket | TravelatorUpdatePacket | TravelatorDeletePacket,
    ) -> None:
        """Apply authorized belt edits through the shared world save schedule."""
        if isinstance(packet, TravelatorDeletePacket):
            await entity_authoring.delete(
                self.services,
                client,
                self.travelator_kind,
                entity_id=packet.travelatorId,
                expected_revision=packet.expectedRevision,
                request_id=packet.requestId,
            )
            return
        action: Literal["add", "update"] = (
            "add" if isinstance(packet, TravelatorAddPacket) else "update"
        )
        belt_id = getattr(packet, "travelatorId", None)
        try:
            if not self.services.can_edit(client, "world.structure.edit"):
                raise TravelatorError("Not authorized to edit world travelators.")
            budget: RateLimitName = (
                "item_updates"
                if isinstance(packet, TravelatorUpdatePacket)
                else "item_changes"
            )
            if not self.services.consume(client, budget):
                raise TravelatorError(
                    "You are changing travelators too quickly. Please wait a moment."
                )
            if isinstance(packet, TravelatorUpdatePacket):
                raise TravelatorError("Use the current travelator property editor.")
            values = packet.model_dump(
                exclude_none=True, exclude={"type", "requestId", "travelatorId"}
            )
            belt = self.services.travelator_service.add(values)
            message = f"Added {belt.name}."
            belt_id = belt.id
            self.services.save()
            await self.services.delivery.broadcast(
                TravelatorUpsertPacket(
                    type="travelator_upsert",
                    travelator=builder_list.with_list_entry(belt),
                )
            )
        except TravelatorError as exc:
            await self.services.delivery.send(
                client,
                TravelatorActionResultPacket(
                    type="travelator_action_result",
                    ok=False,
                    action=action,
                    message=str(exc),
                    travelatorId=belt_id,
                    requestId=packet.requestId,
                ),
            )
            return
        await self.services.delivery.send(
            client,
            TravelatorActionResultPacket(
                type="travelator_action_result",
                ok=True,
                action=action,
                message=message,
                travelatorId=belt_id,
                requestId=packet.requestId,
            ),
        )
        return

    def guard_ridden_incline(self, current: Incline, edited: Incline | None) -> None:
        """Allow presentation and timing edits while preserving occupied geometry."""
        if edited is not None and edited.geometry() == current.geometry():
            return
        riders = self.services.incline_service.riders(
            current.id, self.services.clients()
        )
        if riders:
            raise InclineError(f"{riders[0].nickname} is on {current.name}.")
