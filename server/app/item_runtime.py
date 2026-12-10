"""Authoritative item lifecycle orchestration and packet routing."""

from __future__ import annotations

from typing import TYPE_CHECKING

import asyncio
import logging
import uuid
from copy import deepcopy
from collections.abc import Awaitable, Callable
from functools import partial
from datetime import datetime, timezone
from typing import Any, Literal, Protocol, get_args

from websockets.asyncio.server import ServerConnection

from .auth_service import AuthService
from .client import ClientConnection, RateLimitName, ItemSession
from .acoustics import AcousticPoint
from .delivery import Delivery
from .item_catalog import (
    get_item_definition,
    ITEM_TYPE_LABELS,
    get_item_interaction_metadata,
    get_item_use_cooldown_ms,
    is_known_item_type,
)
from .packet_handlers import PacketHandlers
from .protocol_models import items as item_contracts
from .item_service import ItemService
from .item_playback import emit_reference
from .item_playback_runtime import ItemPlaybackRuntime, PlaybackCallbacks
from .item_sessions import ItemSessions
from .item_rules.model import set_shown_variable
from .item_rules.holdings import held_matches, units
from .item_stacks import add_units, requested_quantity, set_stackable, stack_for
from .item_protection import (
    LOCK_BY_FIELD,
    REFUSALS,
    Lock,
    describe as describe_protection,
    locked,
    manages,
    set_lock,
)
from .item_editor import inspect_fields, projected_editor_fields, resolve_edit
from .item_rules.editor import RulesEditor
from .item_rules.engine import PRESET_AUTHOR, RuleEngine

from .items.switch_capability import quiet_use
from .item_mutations import AuthoredSnapshot, commit_item_mutation
from .item_targets import items_at_position, nearby_items
from .item_geometry import (
    END_COORDINATES,
    ITEM_DIMENSIONS,
    ITEM_SPAN_LIMIT,
    item_bounds,
    move_item,
    validate_item_bounds,
)
from .platform_service import PlatformService
from .incline_service import InclineService
from .region_service import RegionService
from .sound_library import SoundLibrary
from .items.runtime_packets import RuntimePacketRegistry
from .items.runtime_services import RuntimeServices, runtime_services
from .items.runtime_lifecycle import RuntimeLifecycle
from .world_events import WorldEvent, WorldEvents
from .proximity import Proximity
from .world_gate import WorldMutationGate
from .items.registry import create_item_runtimes
from .items.runtime_contract import RuntimeHooks
from .item_type_handlers import get_item_type_handler
from .item_presets import apply_preset
from .teleport_targets import list_teleport_duration
from .teleport_runtime import (
    TeleportDestination,
    TeleportRuntime,
    TeleportRuntimeCallbacks,
)
from .protocol_models.chat import BroadcastChatMessagePacket
from .protocol_models.envelope import ClientPacket
from .protocol_models.items import (
    ItemActionResultPacket,
    ItemActionsPacket,
    ItemActionsResultPacket,
    ItemActionDescriptor,
    ItemAddPacket,
    ItemDeletePacket,
    ItemDropPacket,
    ItemDuplicatePacket,
    ItemHandPacket,
    ItemHandTargetsPacket,
    ItemHandTargetsResultPacket,
    ItemNamedActionPacket,
    ItemPickupPacket,
    ItemPlaybackActionPacket,
    ItemRemovePacket,
    ItemSecondaryUsePacket,
    ItemTransferPacket,
    ItemTransferTargetSummary,
    ItemTransferTargetsPacket,
    ItemTransferTargetsResultPacket,
    ItemUpdatePacket,
    ItemUpsertPacket,
    ItemUsePacket,
    WorldItem,
    ItemInteractionAction,
    ItemInteractionView,
    ItemInteractionPacket,
    ItemInteractionResultPacket,
    ItemSessionExitPacket,
)
from .protocol_models.audio import (
    ItemSoundPlayback,
    ItemUseSoundPacket,
    ElevatorAcousticPhase,
)

LOGGER = logging.getLogger("chgrid.server")
# Passed as prepare_copy's rule_author to keep each rule's own author.
KEEP_RULE_AUTHORS = "<keep rule authors>"
# Quantity prompts for dropping or handing part of a stack.
QUANTITY_PREFIX = "items.quantity."

_ACTION_TEXT = {
    "inspect": ("Inspect", "Read all item properties."),
    "use": ("Use", "Use this item."),
    "secondary_use": ("Secondary action", "Use this item's secondary action."),
    "edit": ("Edit item", "Open this item's editable properties."),
    "rules": ("Rules", "Add, change, test and watch this item's rules."),
    "pickup": ("Pick up item", "Pick up this item on your square."),
    "drop": ("Drop item", "Drop this held item on your square."),
}

if TYPE_CHECKING:
    from .movement_runtime import MovementRuntime


class ItemAudioAdmission(Protocol):
    """Canonical source queries needed by producers, independent of their runtime type."""

    def item_has_listener(self, item: WorldItem) -> bool:
        """Query admitted local listeners without scanning the world roster."""
        ...

    def item_in_range(self, client: ClientConnection, item: WorldItem) -> bool:
        """Use the same source geometry as playback regardless of current gain."""
        ...

    def item_source_point(self, item: WorldItem) -> AcousticPoint:
        """Return a source origin for a subsequently projected world sound event."""
        ...

    def item_listeners(self, item: WorldItem) -> list[ClientConnection]:
        """Return the active listeners an item's use sound would reach."""
        ...

    def prepare_route(
        self,
        listener: ClientConnection,
        origin: tuple[int, int, int],
        destination: tuple[int, int, int],
        duration_ms: int,
        travel: bool,
    ) -> object:
        """Plan a teleport's destination and route sources without moving the listener."""
        ...


class ItemRuntimeHost(Protocol):
    """Server operations required by authoritative item orchestration."""

    auth_service: AuthService
    clients: dict[ServerConnection, ClientConnection]
    delivery: Delivery
    item_service: ItemService
    max_carried_items: int
    max_items_per_user: int
    platform_service: PlatformService
    incline_service: InclineService
    region_service: RegionService
    sound_library: SoundLibrary
    world_events: WorldEvents
    proximity: Proximity
    _world_gate: WorldMutationGate

    @property
    def world_acoustics(self) -> ItemAudioAdmission: ...

    def _client_has_permission(self, client: ClientConnection, key: str) -> bool: ...

    def _consume_rate_limit(
        self, client: ClientConnection, name: RateLimitName
    ) -> bool: ...

    def _is_in_bounds(self, x: int, y: int) -> bool: ...

    def item_choices(self, client: ClientConnection) -> list[dict[str, str]]: ...

    def _floor_name(self, x: int, y: int, z: int) -> str: ...

    def _persist_client_position(
        self, client: ClientConnection, *, force: bool = False
    ) -> None: ...

    def _request_state_save(self) -> None: ...

    @property
    def movement(self) -> MovementRuntime:
        """Publish landing sounds after a relocation through the shared movement rules."""
        ...


class ItemRuntime:
    """Own item-domain routing, shared rules, and per-type runtimes."""

    def __init__(self, host: ItemRuntimeHost) -> None:
        """Compose generic and type-specific item runtimes."""

        self.host = host
        self.delivery = host.delivery
        self.item_last_use_ms: dict[str, int] = {}
        self.rules = RuleEngine(self)
        self.rules_editor = RulesEditor(self)
        self.item_sessions = ItemSessions(self)
        self.playback = ItemPlaybackRuntime(
            host.sound_library,
            PlaybackCallbacks(
                items=lambda: self.items,
                now_ms=lambda: self.item_service.now_ms(),
                broadcast_item=self.broadcast_item,
                clear_metadata=self.clear_playing_metadata,
            ),
        )
        self.runtime_services = runtime_services(self)
        self._packages = create_item_runtimes(self.runtime_services)
        self.runtimes = self._packages.runtimes
        self._runtime_hooks: dict[str, tuple[object, RuntimeHooks]] = {}
        self._event_releases: dict[str, list[Callable[[], None]]] = {}
        try:
            self._register_packets()
            self.teleport = TeleportRuntime(
                TeleportRuntimeCallbacks(
                    delivery=self.delivery,
                    landing_error=lambda x, y, z: (
                        self.host.platform_service.teleport_landing_error(x, y, z)
                    ),
                    persist_client_position=lambda client: (
                        self.host._persist_client_position(client, force=True)
                    ),
                    sync_carried_items=lambda client: self.sync_carried_items(client),
                    now_ms=lambda: self.item_service.now_ms(),
                    is_client_connected=lambda client: any(
                        active is client for active in self.clients.values()
                    ),
                    landing_audio=lambda client, origin: (
                        self.host.movement.publish_landing(client, origin)
                    ),
                    prepare_audio=self._prepare_teleport_audio,
                )
            )
            self.bind_event_subscriptions()
        except BaseException:
            self._packages.dispose()
            self.runtime_services.registration.close()
            raise
        self._lifecycle = RuntimeLifecycle(
            packages=lambda: tuple((kind, self._hooks(kind)) for kind in self.runtimes),
            before_start=self.bind_event_subscriptions,
            stop_shared=self._stop_shared,
            dispose=self._dispose_registrations,
        )
        previous_drop = host.item_service.drop_placement

        def drop(item: WorldItem) -> tuple[int, int, int]:
            return self._disconnect_drop_position(
                item, self.get_client_by_id(item.carrierId or "")
            )

        host.item_service.drop_placement = drop

        def release_drop() -> None:
            if host.item_service.drop_placement is drop:
                host.item_service.drop_placement = previous_drop

        self.runtime_services.registration.own(release_drop)
        self.runtime_services.registration.seal()
        self._packages.seal()

    def _services(self, kind: str) -> RuntimeServices:
        return self._packages.services.get(kind, self.runtime_services)

    def _register_packets(self) -> None:
        self._packet_handlers = PacketHandlers()
        self._packet_handlers.register(
            ItemSessionExitPacket, self._handle_session_exit, owner="items"
        )
        self._packet_handlers.register(
            ItemActionsPacket, self._handle_actions, owner="items"
        )
        self._packet_handlers.register(ItemAddPacket, self._handle_add, owner="items")
        self._packet_handlers.register(
            ItemDuplicatePacket, self._handle_duplicate, owner="items"
        )
        self._packet_handlers.register(
            ItemPickupPacket, self._handle_pickup, owner="items"
        )
        self._packet_handlers.register(ItemDropPacket, self._handle_drop, owner="items")
        self._packet_handlers.register(
            ItemDeletePacket, self._handle_delete, owner="items"
        )
        self._packet_handlers.register(
            ItemTransferTargetsPacket, self._handle_transfer_targets, owner="items"
        )
        self._packet_handlers.register(
            ItemTransferPacket, self._handle_transfer, owner="items"
        )
        self._packet_handlers.register(
            ItemHandTargetsPacket, self._handle_hand_targets, owner="items"
        )
        self._packet_handlers.register(ItemHandPacket, self._handle_hand, owner="items")
        self._packet_handlers.register(ItemUsePacket, self._handle_use, owner="items")
        self._packet_handlers.register(
            ItemInteractionPacket, self._handle_item_interaction, owner="items"
        )
        self._packet_handlers.register(
            ItemSecondaryUsePacket, self._handle_secondary_use, owner="items"
        )
        self._packet_handlers.register(
            ItemPlaybackActionPacket, self._handle_playback_action, owner="items"
        )
        self._packet_handlers.register(
            ItemNamedActionPacket, self._handle_named_action, owner="items"
        )
        self._packet_handlers.register(
            ItemUpdatePacket, self._handle_update, owner="items"
        )
        item_requests = {
            model
            for model in get_args(ClientPacket)
            if model.__module__ == item_contracts.__name__
        }
        self.packet_schemas = RuntimePacketRegistry()
        for kind in self.runtimes:
            runtime = self._hooks(kind)
            if runtime.custom_packets is not None:
                for packet in runtime.custom_packets(self._services(kind)):
                    self.packet_schemas.register(packet)
            register = runtime.packet_handlers
            for packet_type, callback in (
                register(self._services(kind)) if register is not None else {}
            ).items():
                if packet_type not in item_requests:
                    raise ValueError(
                        "Item runtime handlers must own an item-domain request; declare new requests through custom_packets."
                    )
                self._packet_handlers.register(packet_type, callback, owner=kind)

    @property
    def auth_service(self) -> AuthService:
        """Return account data used for ownership transfer targets."""

        return self.host.auth_service

    def _hooks(self, kind: str) -> RuntimeHooks:
        """Resolve a validated callback record, including dynamically registered packages."""
        runtime = self.runtimes.get(kind)
        if runtime is None:
            return RuntimeHooks(shutdown=self._no_runtime_shutdown)
        cached = self._runtime_hooks.get(kind)
        if cached is None or cached[0] is not runtime:
            cached = (runtime, self._packages.bind(kind, runtime))
            self._runtime_hooks[kind] = cached
        return cached[1]

    @staticmethod
    async def _no_runtime_shutdown() -> None:
        """Types without runtime behavior own no asynchronous resources."""

    @property
    def clients(self) -> dict[ServerConnection, ClientConnection]:
        """Return currently connected clients."""

        return self.host.clients

    @property
    def item_service(self) -> ItemService:
        """Return authoritative item persistence and storage."""

        return self.host.item_service

    @property
    def items(self) -> dict[str, WorldItem]:
        """Return the current authoritative item mapping."""

        return self.item_service.items

    @property
    def running(self) -> bool:
        """Whether all registered startup hooks completed successfully."""
        return self._lifecycle.running

    async def start(self) -> None:
        """Start packages atomically, rolling back partial startup before raising."""
        await self._lifecycle.start()

    async def shutdown(self) -> None:
        """Drain all work while retaining idle registrations for restoration."""
        await self._lifecycle.shutdown()

    async def dispose(self) -> None:
        """Permanently retire work and constructor ownership at server exit."""
        # Heard rules listen to public chat for the server's whole life.
        self.host.world_events.release("item_rules")
        await self._lifecycle.dispose()

    def _stop_shared(self) -> Awaitable[None]:
        for kind in tuple(self._event_releases):
            self._release_events(kind)
        self.item_last_use_ms.clear()
        teleport = self.teleport.shutdown()
        rules = self.rules.shutdown()

        async def stopped() -> None:
            await rules
            await teleport

        return stopped()

    def _dispose_registrations(self) -> None:
        self._packages.dispose()
        self.runtime_services.registration.close()

    def _release_events(self, kind: str) -> None:
        for release in self._event_releases.pop(kind, ()):
            try:
                release()
            except Exception:
                LOGGER.exception("runtime subscription release failed kind=%s", kind)

    def bind_event_subscriptions(self) -> None:
        """Bind declared observers idempotently for initial composition or restoration."""
        for kind in self.runtimes:
            owner = "runtime:" + kind
            self._release_events(kind)
            releases = self._event_releases[kind] = []
            register = self._hooks(kind).event_subscriptions
            if register is not None:
                for subscription in register(self._services(kind)):
                    releases.append(
                        self._services(kind).events.subscribe(
                            owner, subscription.kinds, subscription.callback
                        )
                    )

    async def perform_item_use(
        self, client: ClientConnection, item_id: str, expected_version: int
    ) -> None:
        """Apply scheduled use through current session, version and ordinary action rules.

        Call from owned work after event delivery, never inline in an observer.
        The gate protects eligibility checks and the shared action's commit.
        """
        async with self.host._world_gate.operation():
            if (
                self.clients.get(client.websocket) is not client
                or not client.authenticated
                or not client.world_ready
                or client.revoked
                or client.session_replaced
            ):
                return
            item = self.items.get(item_id)
            if item is None or item.version != expected_version:
                await self.send_result(
                    client, False, "use", "Review the current item.", item_id
                )
                return
            if not self.consume_rate_limit(client, "item_updates"):
                await self.send_result(
                    client,
                    False,
                    "use",
                    "You are using this action too quickly.",
                    item_id,
                )
                return
            await self._handle_use(
                client, ItemUsePacket(type="item_use", itemId=item_id)
            )

    async def prepare_client_disconnect(self, client: ClientConnection) -> None:
        """Release per-client item runtime state before position persistence."""

        try:
            await self.item_sessions.close(client, notify=False)
        except Exception:
            LOGGER.exception("disconnect item session release failed id=%s", client.id)
        try:
            await self.teleport.client_disconnected(client)
        except Exception:
            LOGGER.exception("disconnect transition release failed id=%s", client.id)
        for kind in self.runtimes:
            callback = self._hooks(kind).client_disconnected
            if callback is not None:
                try:
                    await callback(client)
                except Exception:
                    LOGGER.exception(
                        "disconnect runtime release failed kind=%s id=%s",
                        kind,
                        client.id,
                    )

    async def release_item_session(
        self, client: ClientConnection, session: ItemSession
    ) -> None:
        """Release every interested package after the shared session identity is retired."""
        self.rules.prompts.session_closed(client, session)
        for kind in self.runtimes:
            callback = self._hooks(kind).session_closed
            if callback is not None:
                try:
                    await callback(client, session)
                except Exception:
                    LOGGER.exception(
                        "item session release failed kind=%s id=%s", kind, client.id
                    )

    def recovery_position(
        self, client: ClientConnection
    ) -> tuple[int, int, int] | None:
        """Ask registered position owners for a supported saved placement."""
        for kind in self.runtimes:
            callback = self._hooks(kind).recovery_position
            if callback is not None and (position := callback(client)) is not None:
                return position
        return None

    async def refresh_controls(self, client: ClientConnection) -> None:
        """Refresh package-owned controls after effective capabilities change."""
        for kind in self.runtimes:
            callback = self._hooks(kind).refresh_controls
            if callback is not None:
                try:
                    await callback(client)
                except Exception:
                    LOGGER.exception("runtime controls refresh failed kind=%s", kind)

    def acoustic_phase(self, item: WorldItem) -> ElevatorAcousticPhase | None:
        """Resolve an item's package-owned moving acoustic barrier, when present."""
        callback = self._hooks(item.type).acoustic_phase
        return callback(item) if callback is not None else None

    def release_carried_items(self, client: ClientConnection) -> list[WorldItem]:
        """Drop everything a leaving client carries, without awaiting.

        Run before the disconnect's first await: once the client leaves the
        roster, a save would otherwise record carried items at their last
        carried square, which can be under a ramp or inside a cabin.
        """

        for kind in self.runtimes:
            callback = self._hooks(kind).prepare_disconnect
            if callback is not None:
                try:
                    callback(client)
                except Exception:
                    LOGGER.exception(
                        "disconnect position recovery failed kind=%s id=%s",
                        kind,
                        client.id,
                    )
        return self.item_service.drop_carried_items_for_disconnect(
            client, lambda item: self._disconnect_drop_position(item, client)
        )

    async def finish_client_disconnect(self, dropped: list[WorldItem]) -> None:
        """Publish the items a disconnecting client dropped and schedule a save.

        Items deleted while the disconnect awaited cleanup are skipped, so
        clients never receive an upsert after the removal.
        """

        for item in dropped:
            if item.id in self.items:
                await self.broadcast_item(item)
        self.request_state_save()

    def _disconnect_drop_position(
        self, item: WorldItem, client: ClientConnection | None
    ) -> tuple[int, int, int]:
        """Prefer the last cell, then the resting anchor, then a fitting platform.

        A carrier on an incline is placed at its nearest endpoint, as when they
        disconnect there.
        """

        previous = self.item_service.resting_positions.get(item.id)
        current = (
            (item.x, item.y, item.z)
            if client is None
            else self.host.incline_service.recovery_landing(client)
            or (client.x, client.y, client.z)
        )
        for position in (current, previous):
            if position is None:
                continue
            candidate = item.model_copy(deep=True)
            move_item(candidate, *position)
            if self._item_footprint_in_bounds(candidate):
                return position
        bounds = item_bounds(item)
        width, depth = bounds[3] - item.x + 1, bounds[4] - item.y + 1
        for z in sorted(self.host.platform_service.elevations):
            position_xy = self.host.platform_service.find_placement(
                width, depth, z, current[:2]
            )
            if position_xy is not None:
                candidate = item.model_copy(deep=True)
                move_item(candidate, *position_xy, z)
                if self._item_footprint_in_bounds(candidate):
                    return (*position_xy, z)
        raise ValueError("No supported placement remains for the carried item.")

    async def sync_carried_items(self, client: ClientConnection) -> None:
        """Keep every item a moving client carries on the client's square.

        Nothing is sent: each web app moves carried items with their carrier's
        published position, so a step costs one position packet however much
        is carried. Late joiners receive the moved items in their snapshot.
        """

        for carried in self.item_service.find_carried_items(client.id):
            move_item(carried, client.x, client.y, client.z)

    async def _prepare_teleport_audio(
        self,
        client: ClientConnection,
        origin: tuple[int, int, int],
        destination: tuple[int, int, int],
        duration_ms: int,
        travel: bool,
    ) -> None:
        """Send destination and route acoustic plans before a teleport starts."""

        await self.delivery.send(
            client,
            self.host.world_acoustics.prepare_route(
                client, origin, destination, duration_ms, travel
            ),
        )

    def client_has_permission(self, client: ClientConnection, key: str) -> bool:
        """Return whether a client has one item-related permission."""

        return self.host._client_has_permission(client, key)

    def consume_rate_limit(self, client: ClientConnection, name: RateLimitName) -> bool:
        """Count one action against a per-client rate limit; return whether it is allowed."""

        return self.host._consume_rate_limit(client, name)

    def request_state_save(self) -> None:
        """Request coalesced persistence after an item mutation."""

        self.host._request_state_save()

    def is_teleporting(self, client: ClientConnection) -> bool:
        """Return whether a client is in a server-authoritative teleport."""

        return self.teleport.is_active(client)

    def teleport_destination_error(self, destination: object) -> str | None:
        """Return a server-side validation error for one item destination."""

        return self.teleport.destination_error(destination)

    async def teleport_actor(
        self,
        client: ClientConnection,
        destination: TeleportDestination,
        style: str = "fade",
    ) -> str | None:
        """Start a teleport for one person, or return why it cannot start.

        Fade takes the usual two seconds. Travel moves at list teleport speed.
        """
        error = self.teleport_destination_error(destination)
        if error is not None:
            return error
        if client.elevator_id is not None:
            return "Leave the elevator before teleporting."
        if style == "travel":
            origin = (client.x, client.y, client.z)
            started = await self.teleport.begin(
                client,
                destination,
                duration_ms=list_teleport_duration(origin, destination),
                style="travel",
            )
        else:
            started = await self.teleport.begin(client, destination)
        if not started:
            return "Teleport could not start."
        return None

    def floor_name(self, x: int, y: int, z: int) -> str:
        """Return the configured label for a floor elevation."""

        return self.host._floor_name(x, y, z)

    def get_client_by_id(self, client_id: str) -> ClientConnection | None:
        """Resolve one connected client by runtime id."""

        for client in self.clients.values():
            if client.id == client_id:
                return client
        return None

    def iter_clients(self) -> tuple[ClientConnection, ...]:
        """Iterate currently joined clients for nearby instrument control refreshes."""
        return tuple(self.clients.values())

    async def handle_packet(
        self, client: ClientConnection, packet: ClientPacket
    ) -> bool:
        """Dispatch only registered item requests after the world's common gates."""
        return await self._packet_handlers.handle(client, packet)

    async def _handle_session_exit(
        self, client: ClientConnection, packet: ItemSessionExitPacket
    ) -> None:
        """Close only the requesting item interaction session."""
        session = client.item_session
        if session is not None and session.item_id == packet.itemId:
            await self.item_sessions.close(
                client, expected_id=packet.sessionId, notify=False
            )

    async def _handle_actions(
        self, client: ClientConnection, packet: ItemActionsPacket
    ) -> None:
        """Project current item targets and effective actions for this actor."""
        candidates = (
            items_at_position(self.items.values(), packet.position)
            if packet.position is not None
            else nearby_items(
                self.items.values(), client, on_incline=self.on_incline(client)
            )
            if packet.nearby
            else list(self.items.values())
        )
        items = [
            item
            for item in candidates
            if packet.itemId is None or item.id == packet.itemId
        ]
        actions = {item.id: self.available_actions(client, item) for item in items}
        await self.delivery.send(
            client,
            ItemActionsResultPacket(
                requestId=packet.requestId,
                itemOrder=[item.id for item in items],
                items=actions,
            ),
        )

    def available_actions(
        self, client: ClientConnection, item: WorldItem
    ) -> list[ItemActionDescriptor]:
        """Project currently applicable item actions from the grid's live state."""

        from .ui_metadata import ITEM_MANAGEMENT_ACTION_DEFINITIONS

        inspect = ItemActionDescriptor(
            id="inspect",
            label=_ACTION_TEXT["inspect"][0],
            tooltip=_ACTION_TEXT["inspect"][1],
        )
        if item.carrierId not in (None, client.id):
            return [inspect]
        nearby = item.carrierId == client.id or self.item_is_on_client_square(
            item, client
        )
        actions: list[ItemActionDescriptor] = []

        def add(action: str) -> None:
            label, tooltip = _ACTION_TEXT[action]
            actions.append(
                ItemActionDescriptor(id=action, label=label, tooltip=tooltip)
            )

        if (
            nearby
            and "usable" in item.capabilities
            and self.client_has_permission(client, "item.use")
        ):
            if self.has_use_action(item):
                add("use")
            if self.has_secondary_action(item):
                add("secondary_use")
            playback = self.sound_playback(item)
            if playback is not None and playback.kind == "playlist":
                actions.extend(
                    ItemActionDescriptor(
                        id=identifier,
                        label=label,
                        tooltip=tooltip,
                        expectedRevision=playback.actionRevision,
                    )
                    for identifier, label, tooltip in (
                        (
                            "playback_next",
                            "Next station or track",
                            "Select the next entry for everyone.",
                        ),
                        (
                            "playback_previous",
                            "Previous station or track",
                            "Select the previous entry for everyone.",
                        ),
                        (
                            "playback_repeat",
                            f"Repeat, {playback.repeat}",
                            "Choose whether playback stops at the end, repeats the current recording or repeats the whole playlist.",
                        ),
                        (
                            "playback_shuffle",
                            f"Shuffle, {'on' if playback.shuffle else 'off'}",
                            "Play playlist entries in a shared random order, or return to their listed order.",
                        ),
                    )
                )
        if nearby and self.client_has_permission(client, "item.use"):
            # Named actions need no use of the item's own.
            actions.extend(
                ItemActionDescriptor(
                    id=f"rule:{rule_id}",
                    label=label,
                    tooltip=tooltip,
                    expectedRevision=revision,
                )
                for rule_id, label, tooltip, revision in self.rules.named_actions(item)
            )
        if "editable" in item.capabilities and self._item_permission(
            client, item, "edit"
        ):
            add("edit")
            if self.rules_editor.permission_error(client, item) is None:
                add("rules")
        if (
            nearby
            and "carryable" in item.capabilities
            and self._can_pickup_drop_item(client, item)
        ):
            if item.carrierId == client.id:
                if not self._locked(client, item, "handDrop"):
                    add("drop")
            elif self._can_receive_carried_item(client, item):
                add("pickup")
        for definition in ITEM_MANAGEMENT_ACTION_DEFINITIONS:
            action = definition["id"]
            allowed = self.client_has_permission(
                client, definition["anyPermission"]
            ) or (
                self._owns_item(client, item)
                and self.client_has_permission(client, definition["ownPermission"])
            )
            if action == "delete":
                allowed = allowed and nearby and self._delete_error(item) is None
            elif action == "hand":
                allowed = (
                    allowed
                    and item.carrierId == client.id
                    and "carryable" in item.capabilities
                    and not self._locked(client, item, "handDrop")
                )
            elif action == "duplicate":
                allowed = (
                    self.creation_error(client) is None
                    and self._placement_error(client) is None
                    and not self._locked(client, item, "duplicate")
                )
            elif action == "transfer":
                allowed = allowed and not self._locked(client, item, "transfer")
            if allowed:
                actions.append(
                    ItemActionDescriptor(
                        id=action,
                        label=definition["label"],
                        tooltip=definition["tooltip"],
                    )
                )
        return [*actions, inspect]

    def _item_permission(
        self, client: ClientConnection, item: WorldItem, action: str
    ) -> bool:
        for lock in ("edit", "transfer"):
            if action == lock and self._locked(client, item, lock):
                return False
        protection = item.protection
        if (
            action == "edit"
            and protection is not None
            and client.user_id == protection.authorityId
            and self.client_has_permission(client, "item.edit.own")
        ):
            # The issuer keeps editing its issued copies, to manage their locks.
            return True
        return self.client_has_permission(client, f"item.{action}.any") or (
            self._owns_item(client, item)
            and self.client_has_permission(client, f"item.{action}.own")
        )

    def _locked(self, client: ClientConnection, item: WorldItem, lock: Lock) -> bool:
        """Whether the item's protection refuses this client the operation."""
        return locked(
            item,
            lock,
            client.user_id,
            self.client_has_permission(client, "item.edit.any"),
        )

    def _delete_error(self, item: WorldItem) -> str | None:
        query = self._hooks(item.type).delete_error
        return query(item) if query is not None else None

    async def _handle_add(
        self, client: ClientConnection, packet: ItemAddPacket
    ) -> None:
        """Handle one add item packet."""

        if error := self.creation_error(client) or self._placement_error(client):
            await self.send_result(client, False, "add", error)
            return
        if not is_known_item_type(packet.itemType):
            await self.send_result(client, False, "add", "Unknown item type.")
            return
        item = self.item_service.default_item(client, packet.itemType)
        if packet.preset is not None:
            try:
                apply_preset(item, packet.preset)
            except ValueError as exc:
                await self.send_result(client, False, "add", str(exc))
                return
        runtime = self._hooks(item.type)
        prepare_add = runtime.prepare_add
        if prepare_add is not None:
            prepare_add(client, item)
        if not self._item_footprint_in_bounds(item):
            await self.send_result(
                client,
                False,
                "add",
                "The item footprint does not fit at this position.",
            )
            return
        self.item_service.add_item(item)
        await self.broadcast_item(item)
        self.request_state_save()
        LOGGER.info(
            "item created by=%s item_id=%s type=%s title=%s x=%d y=%d z=%d",
            client.nickname,
            item.id,
            item.type,
            item.title,
            item.x,
            item.y,
            item.z,
        )
        item_text = f"{item.title} ({self._item_type_label(item)})"
        placement_position = runtime.placement_position
        placed_x, placed_y, placed_z = (
            placement_position(item)
            if placement_position is not None
            else (item.x, item.y, item.z)
        )
        location = f"{placed_x}, {placed_y}, {placed_z}, {self.floor_name(placed_x, placed_y, placed_z)}"
        await self.delivery.broadcast(
            BroadcastChatMessagePacket(
                type="chat_message",
                message=f"{client.nickname} placed {item_text} at {location}.",
                system=True,
            ),
            exclude=client,
        )
        await self.send_result(
            client,
            True,
            "add",
            f"You placed {item_text} at {location}.",
            item.id,
        )
        return

    async def _handle_duplicate(
        self, client: ClientConnection, packet: ItemDuplicatePacket
    ) -> None:
        """Copy a ground or locally held item to the caller's position with fresh runtime state."""

        source = self.items.get(packet.itemId)
        if source is None:
            await self.send_result(client, False, "duplicate", "Item not found.")
            return
        if error := self.creation_error(client) or self._placement_error(client):
            await self.send_result(client, False, "duplicate", error)
            return
        if source.carrierId not in (None, client.id):
            await self.send_result(
                client,
                False,
                "duplicate",
                "Item is carried by another user.",
                source.id,
            )
            return
        if self._locked(client, source, "duplicate"):
            await self.send_result(
                client, False, "duplicate", REFUSALS["duplicate"], source.id
            )
            return
        try:
            item, rules_dropped = self.prepare_copy(
                source,
                client,
                (client.x, client.y, client.z),
                rule_author=client.user_id or client.id
                if self.client_has_permission(client, "item.rules")
                else None,
            )
            self.commit_copy(item)
        except ValueError as exc:
            await self.send_result(client, False, "duplicate", str(exc))
            return
        self.request_state_save()
        await self.broadcast_item(item)
        await self.send_result(
            client,
            True,
            "duplicate",
            f"You duplicated {item.title} ({self._item_type_label(item)}) here."
            + (" Its rules were not copied." if rules_dropped else ""),
            item.id,
        )

    def prepare_copy(
        self,
        source: WorldItem,
        owner: ClientConnection,
        position: tuple[int, int, int],
        *,
        rule_author: str | None,
        carried: bool = False,
    ) -> tuple[WorldItem, bool]:
        """Build an independent copy of `source`, owned by `owner`, without saving it.

        The copy has a fresh identity and runtime state, the source's authored
        properties, footprint and protection. Rules a preset shipped are kept;
        others are re-authored by `rule_author`, or kept as they are when it is
        the keep sentinel, or dropped when it is None. Returns the copy and
        whether rules were dropped; raises ValueError when it can't be placed.
        """
        item = self.item_service.default_item(owner, source.type)
        item.x, item.y, item.z = position
        item.title = source.title
        item.params = deepcopy(source.params)
        item.protection = source.protection
        item.stackable = source.stackable
        rules_dropped = False
        if item.params.get("rules") and rule_author != KEEP_RULE_AUTHORS:
            kept = []
            for rule in item.params["rules"]:
                if rule.get("authorId") == PRESET_AUTHOR:
                    kept.append(rule)
                elif rule_author is not None:
                    kept.append({**rule, "authorId": rule_author})
                else:
                    rules_dropped = True
            item.params["rules"] = kept
        for field, start, new in zip(
            END_COORDINATES, (source.x, source.y, source.z), position
        ):
            endpoint = getattr(source, field)
            if endpoint is not None:
                setattr(item, field, endpoint + new - start)
        runtime = self._hooks(item.type)
        if runtime.prepare_duplicate is not None:
            runtime.prepare_duplicate(owner, item)
        item.params = get_item_type_handler(item.type).validate_update(
            item, deepcopy(item.params)
        )
        if carried:
            item.carrierId = owner.id
        elif not self._item_footprint_in_bounds(item):
            raise ValueError("The item footprint does not fit at this position.")
        return item, rules_dropped

    def commit_copy(self, item: WorldItem) -> None:
        """Run the type's commit hook and add a prepared copy to the world."""
        commit_duplicate = self._hooks(item.type).commit_duplicate
        if commit_duplicate is not None:
            commit_duplicate(item)
        self.item_service.add_item(item)

    async def issue_copies(
        self,
        source_id: str,
        recipient: ClientConnection,
        author_id: str,
        destination: str,
        quantity: int,
        origin: WorldItem,
    ) -> str | None:
        """Give `recipient` new copies of a world item, for the Create item rule.

        The rule's author must be allowed to create items and own the source,
        or administer items, and the source's duplicate lock must allow them.
        Every unit is planned before any is created: ownership limit, carrying
        slots, then the actor's square for overflow, or the chosen square. The
        copies belong to the recipient, keep their rules' authors and record
        their source. Returns why nothing was created, or None.
        """
        source = self.items.get(source_id)
        if source is None:
            return "the source item no longer exists."
        if not recipient.user_id:
            return "only signed-in players can receive items."
        if author_id == PRESET_AUTHOR or not self.account_may(author_id, "item.create"):
            return "the rule's author may not create items."
        administrator = self.account_may(author_id, "item.edit.any")
        if source.createdBy != author_id and not administrator:
            return "the rule's author does not own the source item."
        if locked(source, "duplicate", author_id, administrator):
            return "the source item is protected from duplication."
        here = (recipient.x, recipient.y, recipient.z)
        square = (
            (origin.x, origin.y, origin.z) if destination == "item_square" else here
        )
        received = f"{quantity} {source.title}" if quantity > 1 else source.title
        # A stackable source issues one stack, joining one the person holds if it can.
        stacked = source.stackable
        if stacked and destination == "inventory":
            try:
                probe = self.prepare_copy(
                    source, recipient, here, rule_author=KEEP_RULE_AUTHORS, carried=True
                )[0]
            except ValueError as exc:
                return str(exc).rstrip(".").lower() + "."
            probe.sourceId = source.id
            if (stack := self._carried_stack(recipient, probe)) is not None:
                try:
                    add_units(stack, quantity)
                except ValueError as exc:
                    return str(exc).rstrip(".").lower() + "."
                stack.updatedAt = self.item_service.now_ms()
                self.request_state_save()
                await self.broadcast_item(stack)
                await self.send_text_to(
                    recipient,
                    f"You received {received}. You now have {stack.quantity}.",
                )
                return None
        objects = 1 if stacked else quantity
        limit = self.host.max_items_per_user
        if self._owned_item_count(recipient.user_id) + objects > limit:
            return f"the recipient would own more than {limit} items."
        held = 0
        if destination == "inventory":
            carried = len(self.item_service.find_carried_items(recipient.id))
            held = max(0, min(objects, self.host.max_carried_items - carried))
        if (
            held < objects
            and destination != "item_square"
            and self.on_incline(recipient)
        ):
            return "there is no room to set items down on an incline."
        try:
            copies = [
                self.prepare_copy(
                    source,
                    recipient,
                    here if index < held else square,
                    rule_author=KEEP_RULE_AUTHORS,
                    carried=index < held,
                )[0]
                for index in range(objects)
            ]
        except ValueError as exc:
            return str(exc).rstrip(".").lower() + "."
        for copy in copies:
            copy.sourceId = source.id
            copy.quantity = quantity if stacked else 1
            self.commit_copy(copy)
        self.request_state_save()
        for copy in copies:
            await self.broadcast_item(copy)
        message = f"You received {received}."
        set_down = (quantity if held == 0 else 0) if stacked else objects - held
        if destination == "inventory" and set_down:
            message += (
                f" Your hands are full, so {set_down} "
                f"{'was' if set_down == 1 else 'were'} set down at your feet."
            )
        await self.send_text_to(recipient, message)
        return None

    def rule_may_take(self, item: WorldItem, author_id: str) -> bool:
        """Whether a rule by `author_id` may consume a held item.

        Administrators may take anything. Otherwise the author must be the
        item's protection authority, or, for an unprotected item, its owner or
        the owner of the source it was issued from.
        """
        if author_id == PRESET_AUTHOR or not author_id:
            return False
        if self.account_may(author_id, "item.edit.any"):
            return True
        if item.protection is not None:
            return item.protection.authorityId == author_id
        source = self.items.get(item.sourceId or "")
        return item.createdBy == author_id or (
            source is not None and source.createdBy == author_id
        )

    async def consume_held(
        self, actor: ClientConnection, author_id: str, args: dict, quantity: int
    ) -> str | None:
        """Take `quantity` matching units from what `actor` holds, all or nothing.

        Only units the rule may take count. Smaller stacks are used first;
        emptied items are removed. Returns why nothing was taken, or None.
        """
        held = held_matches(self.items.values(), actor.id, args)
        eligible = [item for item in held if self.rule_may_take(item, author_id)]
        have = units(eligible)
        if have < quantity:
            if units(held) > have:
                return f"this needs {quantity}, and {have} of yours can be used here."
            return f"this needs {quantity}, and you have {have}."
        remaining = quantity
        for item in sorted(eligible, key=lambda i: i.quantity):
            take = min(item.quantity, remaining)
            remaining -= take
            if take == item.quantity:
                await self.discard(item)
            else:
                item.quantity -= take
                item.updatedAt = self.item_service.now_ms()
                await self.broadcast_item(item)
            if not remaining:
                break
        self.request_state_save()
        return None

    def account_may(self, user_id: str, permission: str) -> bool:
        """Whether an account, online or not, currently holds a permission."""
        online = next((c for c in self.clients.values() if c.user_id == user_id), None)
        if online is not None:
            return self.client_has_permission(online, permission)
        return bool(user_id) and self.auth_service.has_permission(user_id, permission)

    async def discard(self, item: WorldItem) -> None:
        """Remove an item from the world through every owner's cleanup, and tell everyone."""
        for kind in self.runtimes:
            callback = self._hooks(kind).item_removed
            if callback is not None:
                await callback(item)
        await self.rules.item_removed(item)
        self.item_service.remove_item(item.id)
        self.item_last_use_ms.pop(item.id, None)
        await self.delivery.broadcast(
            ItemRemovePacket(type="item_remove", itemId=item.id)
        )

    @staticmethod
    def quantity_title(item: WorldItem) -> str:
        """An item's title, followed by its quantity when it is a stack of several."""
        return f"{item.title}, {item.quantity}" if item.quantity > 1 else item.title

    def _carried_stack(
        self, client: ClientConnection, item: WorldItem
    ) -> WorldItem | None:
        """The stack `client` holds that `item` would merge into, if any."""
        return stack_for(item, self.item_service.find_carried_items(client.id))

    async def _merge(self, item: WorldItem, stack: WorldItem) -> WorldItem:
        """Add `item`'s units to `stack`, retire `item` and publish the stack."""
        add_units(stack, item.quantity)
        stack.updatedAt = self.item_service.now_ms()
        await self.discard(item)
        await self.broadcast_item(stack)
        return stack

    async def _split(self, item: WorldItem, count: int) -> WorldItem:
        """Take `count` units off a stack as a fresh item in the same place.

        The new stack keeps the owner, source and protection, and counts as
        one more owned item, so the owner's limit applies.
        """
        limit = self.host.max_items_per_user
        if self._owned_item_count(item.createdBy) >= limit:
            raise ValueError(
                f"Splitting this stack would pass its owner's limit of {limit} items."
            )
        now = self.item_service.now_ms()
        piece = item.model_copy(
            deep=True,
            update={
                "id": str(uuid.uuid4()),
                "quantity": count,
                "version": 1,
                "createdAt": now,
                "updatedAt": now,
            },
        )
        item.quantity -= count
        item.updatedAt = now
        self.item_service.add_item(piece)
        await self.broadcast_item(item)
        return piece

    async def _ask_quantity(
        self, client: ClientConnection, item: WorldItem, verb: str, target: str = ""
    ) -> None:
        """Ask how many units of a stack to drop or hand, offering all of them."""
        session_id = await self.item_sessions.open(
            client, item.id, "interaction", accepts_interaction=True, renew=True
        )
        if session_id is None:
            return
        await self.delivery.send(
            client,
            ItemInteractionResultPacket(
                type="item_interaction_result",
                itemId=item.id,
                ok=True,
                sessionId=session_id,
                sessionKind="interaction",
                view=ItemInteractionView(
                    id="items.quantity",
                    kind="text",
                    title=f"{verb.capitalize()} how many of {item.title}? 1 to {item.quantity}.",
                    label="Quantity",
                    value=str(item.quantity),
                    maxLength=16,
                    submitLabel=verb.capitalize(),
                    submit=ItemInteractionAction(
                        id=QUANTITY_PREFIX + verb, data={"target": target}
                    ),
                ),
            ),
        )

    async def _answer_quantity(
        self, client: ClientConnection, packet: ItemInteractionPacket
    ) -> None:
        """Drop or hand the number of units typed into a quantity prompt."""
        item = self.items.get(packet.itemId)
        session = client.item_session
        verb = packet.action.id.removeprefix(QUANTITY_PREFIX)

        async def finish(ok: bool, message: str = "", close: bool = True) -> None:
            await self.delivery.send(
                client,
                ItemInteractionResultPacket(
                    type="item_interaction_result",
                    itemId=packet.itemId,
                    requestId=packet.requestId,
                    sessionId=packet.sessionId,
                    ok=ok,
                    close=close,
                    message=message,
                ),
            )

        if (
            item is None
            or session is None
            or verb not in ("drop", "hand")
            or item.carrierId != client.id
        ):
            await finish(False, "You are no longer carrying that item.")
            return
        try:
            count = requested_quantity(packet.value or "", item.quantity)
        except ValueError as exc:
            await finish(False, str(exc), close=False)
            return
        await self.item_sessions.close(client, expected_id=session.id, notify=False)
        await finish(True)
        if verb == "drop":
            await self._handle_drop(
                client, ItemDropPacket(type="item_drop", itemId=item.id, quantity=count)
            )
        else:
            await self._handle_hand(
                client,
                ItemHandPacket(
                    type="item_hand",
                    itemId=item.id,
                    targetUserId=str(packet.action.data.get("target", "")),
                    quantity=count,
                ),
            )

    async def _handle_pickup(
        self, client: ClientConnection, packet: ItemPickupPacket
    ) -> None:
        """Handle one pickup item packet."""

        pickup_item = self.items.get(packet.itemId)
        if not pickup_item:
            await self.send_result(client, False, "pickup", "Item not found.")
            return
        if "carryable" not in pickup_item.capabilities:
            await self.send_result(
                client,
                False,
                "pickup",
                "That item cannot be carried.",
                pickup_item.id,
            )
            return
        if pickup_item.carrierId and pickup_item.carrierId != client.id:
            await self.send_result(
                client,
                False,
                "pickup",
                "Item is already being carried.",
                pickup_item.id,
            )
            return
        if pickup_item.carrierId != client.id and not self._can_receive_carried_item(
            client, pickup_item
        ):
            await self.send_result(
                client,
                False,
                "pickup",
                f"You can carry at most {self.host.max_carried_items} "
                f"{'item' if self.host.max_carried_items == 1 else 'items'}.",
                pickup_item.id,
            )
            return
        if pickup_item.carrierId is None and (
            not self.item_is_on_client_square(pickup_item, client)
        ):
            await self.send_result(
                client,
                False,
                "pickup",
                "Item is not on your square.",
                pickup_item.id,
            )
            return
        if not self._item_permission(client, pickup_item, "pickup_drop"):
            await self.send_result(
                client,
                False,
                "pickup",
                "Not authorized to pick up this item.",
                pickup_item.id,
            )
            return
        from_ground = pickup_item.carrierId is None
        picked_text = self.quantity_title(pickup_item)
        pickup_item.carrierId = client.id
        move_item(pickup_item, client.x, client.y, client.z)
        pickup_item.updatedAt = self.item_service.now_ms()
        actor_id, actor_name = self._item_updated_actor(client)
        pickup_item.updatedBy = actor_id
        pickup_item.updatedByName = actor_name
        if from_ground and (stack := self._carried_stack(client, pickup_item)):
            # Picked-up units join the stack already held: no new slot.
            pickup_item = await self._merge(pickup_item, stack)
        else:
            await self.broadcast_item(pickup_item)
        self.request_state_save()
        item_text = f"{picked_text} ({self._item_type_label(pickup_item)})"
        await self.delivery.broadcast(
            BroadcastChatMessagePacket(
                type="chat_message",
                message=f"{client.nickname} picked up {item_text}.",
                system=True,
            ),
            exclude=client,
        )
        await self.send_result(
            client,
            True,
            "pickup",
            f"Picked up {picked_text}."
            + (
                f" You now have {pickup_item.quantity}."
                if pickup_item.quantity > 1
                and picked_text != self.quantity_title(pickup_item)
                else ""
            ),
            pickup_item.id,
        )
        if from_ground:
            self.rules.fire("picked_up", pickup_item, client)
        return

    async def _handle_drop(
        self, client: ClientConnection, packet: ItemDropPacket
    ) -> None:
        """Handle one drop item packet."""

        drop_item = self.items.get(packet.itemId)
        if not drop_item:
            await self.send_result(client, False, "drop", "Item not found.")
            return
        if drop_item.carrierId != client.id:
            await self.send_result(
                client,
                False,
                "drop",
                "You are not carrying that item.",
                drop_item.id,
            )
            return
        count = packet.quantity or drop_item.quantity
        if count > drop_item.quantity:
            await self.send_result(
                client,
                False,
                "drop",
                f"You only have {drop_item.quantity}.",
                drop_item.id,
            )
            return
        if self.on_incline(client):
            await self.send_result(
                client,
                False,
                "drop",
                "Step off the incline to drop items.",
                drop_item.id,
            )
            return
        if not self.host._is_in_bounds(client.x, client.y):
            await self.send_result(
                client,
                False,
                "drop",
                "Drop position is out of bounds.",
                drop_item.id,
            )
            return
        if not self._item_permission(client, drop_item, "pickup_drop"):
            await self.send_result(
                client,
                False,
                "drop",
                "Not authorized to drop this item.",
                drop_item.id,
            )
            return
        if self._locked(client, drop_item, "handDrop"):
            await self.send_result(
                client, False, "drop", REFUSALS["handDrop"], drop_item.id
            )
            return
        if drop_item.quantity > 1 and packet.quantity is None:
            await self._ask_quantity(client, drop_item, "drop")
            return
        placed = drop_item.model_copy(deep=True)
        move_item(placed, client.x, client.y, client.z)
        if not self._item_footprint_in_bounds(placed):
            await self.send_result(
                client,
                False,
                "drop",
                "The item footprint does not fit at this position.",
                drop_item.id,
            )
            return
        if count < drop_item.quantity:
            try:
                drop_item = await self._split(drop_item, count)
            except ValueError as exc:
                await self.send_result(client, False, "drop", str(exc), drop_item.id)
                return
        drop_item.carrierId = None
        move_item(drop_item, client.x, client.y, client.z)
        self.item_service.resting_positions[drop_item.id] = (
            drop_item.x,
            drop_item.y,
            drop_item.z,
        )
        drop_item.updatedAt = self.item_service.now_ms()
        actor_id, actor_name = self._item_updated_actor(client)
        drop_item.updatedBy = actor_id
        drop_item.updatedByName = actor_name
        await self.broadcast_item(drop_item)
        self.request_state_save()
        item_text = (
            f"{self.quantity_title(drop_item)} ({self._item_type_label(drop_item)})"
        )
        await self.delivery.broadcast(
            BroadcastChatMessagePacket(
                type="chat_message",
                message=f"{client.nickname} dropped {item_text} at {drop_item.x}, {drop_item.y}, {drop_item.z}, {self.floor_name(drop_item.x, drop_item.y, drop_item.z)}.",
                system=True,
            ),
            exclude=client,
        )
        await self.send_result(
            client,
            True,
            "drop",
            f"Dropped {self.quantity_title(drop_item)} at {drop_item.x}, {drop_item.y}, {drop_item.z}, {self.floor_name(drop_item.x, drop_item.y, drop_item.z)}.",
            drop_item.id,
        )
        self.rules.fire("dropped", drop_item, client)
        return

    async def _handle_delete(
        self, client: ClientConnection, packet: ItemDeletePacket
    ) -> None:
        """Handle one delete item packet."""

        delete_item = self.items.get(packet.itemId)
        if not delete_item:
            await self.send_result(client, False, "delete", "Item not found.")
            return
        if delete_item.carrierId and delete_item.carrierId != client.id:
            await self.send_result(
                client,
                False,
                "delete",
                "Item is being carried by another user.",
                delete_item.id,
            )
            return
        delete_error = self._delete_error(delete_item)
        if delete_error is not None:
            await self.send_result(
                client,
                False,
                "delete",
                delete_error,
                delete_item.id,
            )
            return
        if delete_item.carrierId is None and (
            not self.item_is_on_client_square(delete_item, client)
        ):
            await self.send_result(
                client,
                False,
                "delete",
                "Item is not on your square.",
                delete_item.id,
            )
            return
        if not self._item_permission(client, delete_item, "delete"):
            await self.send_result(
                client,
                False,
                "delete",
                "Not authorized to delete this item.",
                delete_item.id,
            )
            return
        LOGGER.info(
            "item deleted by=%s item_id=%s type=%s title=%s",
            client.nickname,
            delete_item.id,
            delete_item.type,
            delete_item.title,
        )
        await self.discard(delete_item)
        self.request_state_save()
        item_text = (
            f"{self.quantity_title(delete_item)} ({self._item_type_label(delete_item)})"
        )
        await self.delivery.broadcast(
            BroadcastChatMessagePacket(
                type="chat_message",
                message=f"{client.nickname} deleted {item_text}.",
                system=True,
            ),
            exclude=client,
        )
        await self.send_result(
            client, True, "delete", f"You deleted {item_text}.", delete_item.id
        )
        return

    async def _get_transfer_source(
        self, client: ClientConnection, item_id: str
    ) -> WorldItem | None:
        """Validate the selected item for both transfer stages."""
        item = self.items.get(item_id)
        if item is None:
            await self.send_result(client, False, "transfer", "Item not found.")
            return None
        if item.carrierId not in (None, client.id):
            await self.send_result(
                client,
                False,
                "transfer",
                "Item is carried by another user.",
                item.id,
            )
            return None
        if self._locked(client, item, "transfer"):
            await self.send_result(
                client, False, "transfer", REFUSALS["transfer"], item.id
            )
            return None
        if not self._item_permission(client, item, "transfer"):
            await self.send_result(
                client,
                False,
                "transfer",
                "Not authorized to transfer this item.",
                item.id,
            )
            return None
        return item

    async def _handle_transfer_targets(
        self, client: ClientConnection, packet: ItemTransferTargetsPacket
    ) -> None:
        """Handle one transfer targets item packet."""
        transfer_targets_item = await self._get_transfer_source(client, packet.itemId)
        if transfer_targets_item is None:
            return
        users = self.auth_service.list_users_for_admin()
        connected_user_ids = {
            other.user_id
            for other in self.clients.values()
            if other.authenticated and other.user_id
        }
        targets = [
            ItemTransferTargetSummary(
                userId=str(entry["id"]),
                username=str(entry["username"]),
                online=str(entry["id"]) in connected_user_ids,
            )
            for entry in users
            if str(entry.get("status")) == "active"
            and str(entry["id"]) != transfer_targets_item.createdBy
        ]
        await self.delivery.send(
            client,
            ItemTransferTargetsResultPacket(
                type="item_transfer_targets",
                itemId=transfer_targets_item.id,
                targets=targets,
            ),
        )
        return

    async def _handle_transfer(
        self, client: ClientConnection, packet: ItemTransferPacket
    ) -> None:
        """Handle one transfer item packet."""

        transfer_item = await self._get_transfer_source(client, packet.itemId)
        if transfer_item is None:
            return
        target_user_id = str(packet.targetUserId).strip()
        if not target_user_id:
            await self.send_result(
                client,
                False,
                "transfer",
                "Target user is not available.",
                transfer_item.id,
            )
            return
        target = self._authenticated_client_for_user(target_user_id)
        stored_username = (
            None if target else self.auth_service.get_username_by_id(target_user_id)
        )
        if target is None and stored_username is None:
            await self.send_result(
                client,
                False,
                "transfer",
                "Target user is not available.",
                transfer_item.id,
            )
            return
        # Account lookup accepts any spelling of the numeric id; store the
        # canonical one so ownership checks and the item cap see one owner.
        target_user_id = str(int(target_user_id)) if target is None else target_user_id
        if transfer_item.createdBy == target_user_id:
            await self.send_result(
                client,
                False,
                "transfer",
                "Item already belongs to that user.",
                transfer_item.id,
            )
            return
        max_items = self.host.max_items_per_user
        if self._owned_item_count(target_user_id) >= max_items:
            await self.send_result(
                client,
                False,
                "transfer",
                f"That user already owns the maximum of {max_items} items.",
                transfer_item.id,
            )
            return
        target_username = (
            target.username
            if target and target.username
            else target.nickname
            if target
            else stored_username or target_user_id
        )
        before = AuthoredSnapshot.capture(transfer_item)
        transfer_item.createdBy = target_user_id
        transfer_item.createdByName = target_username
        commit_item_mutation(
            transfer_item,
            before,
            now_ms=self.item_service.now_ms(),
            actor=self._item_updated_actor(client),
            force_revision=True,
        )
        await self.broadcast_item(transfer_item)
        self.request_state_save()
        item_text = f"{transfer_item.title} ({self._item_type_label(transfer_item)})"
        await self.delivery.broadcast(
            BroadcastChatMessagePacket(
                type="chat_message",
                message=f"{client.nickname} transferred {item_text} to {target_username}.",
                system=True,
            ),
            exclude=client,
        )
        await self.send_result(
            client,
            True,
            "transfer",
            f"You transferred {item_text} to {target_username}.",
            transfer_item.id,
        )
        return

    async def _handle_hand_targets(
        self, client: ClientConnection, packet: ItemHandTargetsPacket
    ) -> None:
        """Return nearby authenticated users who can receive a carried item."""

        hand_item = self.items.get(packet.itemId)
        if not hand_item:
            await self.send_result(client, False, "hand", "Item not found.")
            return
        source_error = self._hand_source_error(client, hand_item)
        if source_error:
            await self.send_result(client, False, "hand", source_error, hand_item.id)
            return

        active_user_names = {
            str(entry["id"]): str(entry["username"])
            for entry in self.auth_service.list_users_for_admin()
            if str(entry.get("status")) == "active"
        }
        target_clients: dict[str, ClientConnection] = {}
        for target in self.clients.values():
            if target.user_id not in active_user_names:
                continue
            if not self._can_hand_to_target(client, target, hand_item):
                continue
            target_user_id = target.user_id
            if target_user_id is None:
                continue
            target_clients.setdefault(target_user_id, target)
        targets = [
            ItemTransferTargetSummary(
                userId=user_id,
                username=target.username
                or target.nickname
                or active_user_names.get(user_id, user_id),
                online=True,
            )
            for user_id, target in target_clients.items()
        ]
        await self.delivery.send(
            client,
            ItemHandTargetsResultPacket(
                type="item_hand_targets", itemId=hand_item.id, targets=targets
            ),
        )

    async def _handle_hand(
        self, client: ClientConnection, packet: ItemHandPacket
    ) -> None:
        """Hand one carried item to a nearby user without changing ownership."""

        hand_item = self.items.get(packet.itemId)
        if not hand_item:
            await self.send_result(client, False, "hand", "Item not found.")
            return
        source_error = self._hand_source_error(client, hand_item)
        if source_error:
            await self.send_result(client, False, "hand", source_error, hand_item.id)
            return
        target_user_id = str(packet.targetUserId).strip()
        if not target_user_id:
            await self.send_result(
                client,
                False,
                "hand",
                "Target user is not available.",
                hand_item.id,
            )
            return
        target = self._hand_target_for_user(client, hand_item, target_user_id)
        if target is None:
            await self.send_result(
                client,
                False,
                "hand",
                "That user is not nearby or cannot receive the item.",
                hand_item.id,
            )
            return
        count = packet.quantity or hand_item.quantity
        if count > hand_item.quantity:
            await self.send_result(
                client,
                False,
                "hand",
                f"You only have {hand_item.quantity}.",
                hand_item.id,
            )
            return
        if hand_item.quantity > 1 and packet.quantity is None:
            await self._ask_quantity(client, hand_item, "hand", target_user_id)
            return
        if count < hand_item.quantity:
            try:
                hand_item = await self._split(hand_item, count)
            except ValueError as exc:
                await self.send_result(client, False, "hand", str(exc), hand_item.id)
                return

        target_username = target.username or target.nickname or target_user_id
        before = AuthoredSnapshot.capture(hand_item)
        handed_text = self.quantity_title(hand_item)
        hand_item.carrierId = target.id
        move_item(hand_item, target.x, target.y, target.z)
        commit_item_mutation(
            hand_item,
            before,
            now_ms=self.item_service.now_ms(),
            actor=self._item_updated_actor(client),
            force_revision=True,
        )
        if stack := self._carried_stack(target, hand_item):
            hand_item = await self._merge(hand_item, stack)
        else:
            await self.broadcast_item(hand_item)
        self.request_state_save()
        item_text = f"{handed_text} ({self._item_type_label(hand_item)})"
        await self.delivery.broadcast(
            BroadcastChatMessagePacket(
                type="chat_message",
                message=f"{client.nickname} handed {item_text} to {target_username}.",
                system=True,
            ),
            exclude=client,
        )
        await self.send_result(
            client,
            True,
            "hand",
            f"You handed {item_text} to {target_username}.",
            hand_item.id,
        )
        # Handing is one transition: Handed only, never Dropped then Picked up.
        self.rules.fire(
            "handed",
            hand_item,
            client,
            event={"values": {"recipient": target_username}},
        )

    def _can_hand_to_target(
        self, client: ClientConnection, target: ClientConnection, item: WorldItem
    ) -> bool:
        """Return whether one nearby connection can receive a handoff."""

        if not target.authenticated or not target.user_id:
            return False
        if target.id == client.id or target.user_id == client.user_id:
            return False
        places = self.host.incline_service
        if places.place(target).level != places.place(client).level:
            return False
        if max(abs(target.x - client.x), abs(target.y - client.y)) > 5:
            return False
        if not self._can_pickup_drop_item(target, item):
            return False
        return self._can_receive_carried_item(target, item)

    def _hand_source_error(
        self, client: ClientConnection, item: WorldItem
    ) -> str | None:
        """Return a concise validation error for a handoff source item."""

        if item.carrierId != client.id:
            return "You must be carrying that item to hand it to someone."
        if "carryable" not in item.capabilities:
            return "That item cannot be handed to someone."
        if not self._can_pickup_drop_item(client, item):
            return "Not authorized to hand this item."
        if self._locked(client, item, "handDrop"):
            return REFUSALS["handDrop"]
        return None

    def _hand_target_for_user(
        self, client: ClientConnection, item: WorldItem, target_user_id: str
    ) -> ClientConnection | None:
        """Resolve a currently eligible handoff target for final validation."""

        return next(
            (
                target
                for target in self.clients.values()
                if target.user_id == target_user_id
                and self._can_hand_to_target(client, target, item)
            ),
            None,
        )

    def has_use_action(self, item: WorldItem) -> bool:
        """Whether using the item does something: its own use or a Used rule.

        A use sound alone is not an action. Offers and uses share this check.
        """
        if self._hooks(item.type).handle_use is not None:
            return True
        if get_item_type_handler(item.type).use is not quiet_use:
            return True
        return self.rules.offers(item, "used")

    def has_secondary_action(self, item: WorldItem) -> bool:
        """Whether the item has its own secondary action or a Secondary use rule."""
        if get_item_interaction_metadata(item.type).get("secondaryUse"):
            return True
        return self.rules.offers(item, "secondary_used")

    async def _handle_use(
        self, client: ClientConnection, packet: ItemUsePacket
    ) -> None:
        """Handle one use item packet."""

        if not self.client_has_permission(client, "item.use"):
            await self.send_result(client, False, "use", "Not authorized to use items.")
            return
        use_item = self.items.get(packet.itemId)
        if not use_item:
            await self.send_result(client, False, "use", "Item not found.")
            return
        if use_item.carrierId not in (None, client.id):
            await self.send_result(
                client, False, "use", "Item is not available.", use_item.id
            )
            return
        if use_item.carrierId is None and (
            not self.item_is_on_client_square(use_item, client)
        ):
            await self.send_result(
                client, False, "use", "Item is not on your square.", use_item.id
            )
            return
        if self.is_teleporting(client):
            await self.send_result(
                client,
                False,
                "use",
                "You are already in a teleport transition.",
                use_item.id,
            )
            return
        if not self.has_use_action(use_item):
            await self.send_result(
                client, False, "use", "You cannot use this item.", use_item.id
            )
            return
        runtime = self._hooks(use_item.type)
        handle_use = runtime.handle_use
        if handle_use is not None:
            await handle_use(client, use_item)
            return
        handler = get_item_type_handler(use_item.type)
        now_ms = self.item_service.now_ms()
        cooldown_ms = self.use_cooldown_ms(use_item)
        last_use_ms = self.item_last_use_ms.get(use_item.id)
        if last_use_ms is not None and now_ms - last_use_ms < cooldown_ms:
            remaining_ms = cooldown_ms - (now_ms - last_use_ms)
            remaining_seconds = max(0.1, round(remaining_ms / 1000, 1))
            await self.send_result(
                client,
                False,
                "use",
                f"{use_item.title} is on cooldown for {remaining_seconds:.1f} s.",
                use_item.id,
            )
            return
        before = AuthoredSnapshot.capture(use_item)
        try:
            use_result = handler.use(use_item, client.nickname)
        except ValueError as exc:
            await self.send_result(client, False, "use", str(exc), use_item.id)
            return

        validated_params: dict | None = None
        if use_result.updated_params is not None:
            try:
                validated_params = handler.validate_update(
                    use_item, {**use_item.params, **use_result.updated_params}
                )
            except ValueError as exc:
                await self.send_result(client, False, "use", str(exc), use_item.id)
                return

        if validated_params is not None:
            use_item.params = validated_params
            commit_item_mutation(
                use_item, before, now_ms=now_ms, actor=self._item_updated_actor(client)
            )
            self.request_state_save()
            await self.broadcast_item(use_item)

        self.item_last_use_ms[use_item.id] = now_ms
        await self.send_item_text(use_item, use_result.others_message, exclude=client)
        if use_result.play_use_sound:
            await self._play_item_use_sound(use_item)
        after_use = runtime.after_use
        if after_use is not None and not await after_use(
            self._services(use_item.type), client, use_item
        ):
            return
        await self.send_result(
            client,
            True,
            "use",
            use_result.self_message,
            use_item.id,
            interaction=use_result.interaction,
        )
        self.rules.fire("used", use_item, client, use_result.result_text)
        schedule_result = runtime.schedule_result
        if schedule_result is not None:
            schedule_result(client, use_item, use_result)
        return

    async def _handle_secondary_use(
        self, client: ClientConnection, packet: ItemSecondaryUsePacket
    ) -> None:
        """Handle one secondary use item packet."""

        if not self.client_has_permission(client, "item.use"):
            await self.send_result(
                client, False, "secondary_use", "Not authorized to use items."
            )
            return
        if self.is_teleporting(client):
            await self.send_result(
                client,
                False,
                "secondary_use",
                "You are already in a teleport transition.",
            )
            return
        secondary_item = self.items.get(packet.itemId)
        if not secondary_item:
            await self.send_result(client, False, "secondary_use", "Item not found.")
            return
        if secondary_item.carrierId not in (None, client.id):
            await self.send_result(
                client,
                False,
                "secondary_use",
                "Item is not available.",
                secondary_item.id,
            )
            return
        if secondary_item.carrierId is None and (
            not self.item_is_on_client_square(secondary_item, client)
        ):
            await self.send_result(
                client,
                False,
                "secondary_use",
                "Item is not on your square.",
                secondary_item.id,
            )
            return
        secondary_hook = self._hooks(secondary_item.type).before_secondary_use
        if secondary_hook is not None and await secondary_hook(
            self._services(secondary_item.type), client, secondary_item
        ):
            return
        handler = get_item_type_handler(secondary_item.type)
        if handler.secondary_use is None:
            if not self.rules.offers(secondary_item, "secondary_used"):
                await self.send_result(
                    client,
                    False,
                    "secondary_use",
                    "No secondary action available.",
                    secondary_item.id,
                )
                return
            # A rule-only secondary action: the rules say what happens.
            await self.send_result(client, True, "secondary_use", "", secondary_item.id)
            self.rules.fire("secondary_used", secondary_item, client, "")
            return
        before = AuthoredSnapshot.capture(secondary_item)
        try:
            secondary_result = handler.secondary_use(
                secondary_item,
                client.nickname,
            )
        except ValueError as exc:
            await self.send_result(
                client, False, "secondary_use", str(exc), secondary_item.id
            )
            return
        if secondary_result.updated_params is not None:
            try:
                secondary_item.params = handler.validate_update(
                    secondary_item,
                    {**secondary_item.params, **secondary_result.updated_params},
                )
            except ValueError as exc:
                await self.send_result(
                    client, False, "secondary_use", str(exc), secondary_item.id
                )
                return
            commit_item_mutation(
                secondary_item,
                before,
                now_ms=self.item_service.now_ms(),
                actor=self._item_updated_actor(client),
            )
            self.request_state_save()
            await self.broadcast_item(secondary_item)
        await self.send_item_text(
            secondary_item, secondary_result.others_message, exclude=client
        )
        await self.send_result(
            client,
            True,
            "secondary_use",
            secondary_result.self_message,
            secondary_item.id,
            interaction=secondary_result.interaction,
        )
        self.rules.fire(
            "secondary_used", secondary_item, client, secondary_result.result_text
        )
        return

    async def _handle_item_interaction(
        self, client: ClientConnection, packet: ItemInteractionPacket
    ) -> None:
        """Authorize an item plugin's ordinary interaction against current state."""

        if self.rules.prompts.owns(packet.action):
            await self.rules.prompts.respond(client, packet)
            return
        item = self.items.get(packet.itemId)
        session = client.item_session
        if packet.sessionId is not None and (
            session is None
            or session.id != packet.sessionId
            or session.item_id != packet.itemId
            or not session.accepts_interaction
        ):
            await self.delivery.send(
                client,
                ItemInteractionResultPacket(
                    type="item_interaction_result",
                    itemId=packet.itemId,
                    requestId=packet.requestId,
                    sessionId=packet.sessionId,
                    ok=False,
                    message="This interaction has ended.",
                ),
            )
            return
        if packet.action.id.startswith(QUANTITY_PREFIX):
            await self._answer_quantity(client, packet)
            return
        rules = self.rules_editor.owns(packet.action)
        requires_proximity = not rules and (
            session.requires_proximity
            if session and session.item_id == packet.itemId
            else True
        )
        error = self.item_sessions.error(client, packet.itemId, requires_proximity)
        result = None
        unavailable = error is not None
        if error is not None:
            await self.item_sessions.close(client, notify=False)
        else:
            assert item is not None
            handler = get_item_type_handler(item.type)
            try:
                if rules:
                    result = await self.rules_editor.interact(
                        client, item, packet.action, packet.value
                    )
                else:
                    if handler.interact is None:
                        raise ValueError("This item has no managed interaction.")
                    before = AuthoredSnapshot.capture(item)
                    result = handler.interact(item, packet.action, packet.value)
                    if result.updated_params is not None:
                        if not self.consume_rate_limit(client, "item_updates"):
                            raise ValueError(
                                "You are changing items too quickly. Please wait a moment."
                            )
                        candidate = item.model_copy(
                            update={"params": {**item.params, **result.updated_params}}
                        )
                        item.params = handler.validate_update(
                            candidate, candidate.params
                        )
                        commit_item_mutation(
                            item,
                            before,
                            now_ms=self.item_service.now_ms(),
                            actor=self._item_updated_actor(client),
                            force_revision=True,
                        )
                        self.request_state_save()
                        await self.broadcast_item(item)
                        if result.play_use_sound:
                            await self._play_item_use_sound(item)
                        # Delivery can yield to another writer. Refresh read-only
                        # projections from the latest canonical item afterward.
                        if result.view.refresh is not None:
                            refreshed = handler.interact(
                                item, result.view.refresh, None
                            )
                            result = type(result)(
                                view=refreshed.view, message=result.message
                            )
            except ValueError as exc:
                error = str(exc)
        session_id = session.id if session is not None else None
        session_kind = (
            session.kind
            if session and session.item_id == packet.itemId
            else "interaction"
        )
        if result is not None and error is None:
            session_kind = result.view.sessionKind
            session_id = await self.item_sessions.open(
                client,
                packet.itemId,
                session_kind,
                requires_proximity=result.view.requiresProximity,
                accepts_interaction=True,
            )
            if session_id is None:
                error = "The item is no longer available here."
                unavailable = True
        await self.delivery.send(
            client,
            ItemInteractionResultPacket(
                type="item_interaction_result",
                itemId=packet.itemId,
                requestId=packet.requestId,
                ok=error is None,
                message=error or (result.message if result else ""),
                view=result.view if result and error is None else None,
                close=unavailable,
                sessionId=session_id,
                sessionKind=session_kind,
            ),
        )

    async def _handle_named_action(
        self, client: ClientConnection, packet: ItemNamedActionPacket
    ) -> None:
        """Run the named action rule a player chose, if it is still offered to them.

        The offer is projected again from current state, so distance,
        permissions, a held item changing hands and an edited, disabled or
        deleted rule all refuse a choice made from an older menu, and a rule
        edited since the menu opened is refused rather than run as changed.
        """
        item = self.items.get(packet.itemId)
        offers = self.available_actions(client, item) if item is not None else []
        offer = next((a for a in offers if a.id == f"rule:{packet.ruleId}"), None)
        if item is None or offer is None:
            await self.send_result(
                client,
                False,
                "named_action",
                "This item action is no longer available.",
                packet.itemId,
            )
            return
        if offer.expectedRevision != packet.expectedRevision:
            await self.send_result(
                client,
                False,
                "named_action",
                "This item action has changed. Open the menu again.",
                item.id,
            )
            return
        if self.is_teleporting(client):
            await self.send_result(
                client,
                False,
                "named_action",
                "You are already in a teleport transition.",
                item.id,
            )
            return
        self.rules.fire_named(item, packet.ruleId, client)
        await self.send_result(client, True, "named_action", "", item.id)

    async def _handle_playback_action(
        self, client: ClientConnection, packet: ItemPlaybackActionPacket
    ) -> None:
        """Apply a radio operation using current proximity and the current playhead."""

        item = self.items.get(packet.itemId)
        if item is None or not any(
            action.id == f"playback_{packet.action}"
            for action in self.available_actions(client, item)
        ):
            await self.send_result(
                client,
                False,
                "playback",
                "This playlist action is no longer available.",
                packet.itemId,
            )
            return
        if self.is_teleporting(client) or not self.consume_rate_limit(
            client, "item_updates"
        ):
            await self.send_result(
                client,
                False,
                "playback",
                "Wait a moment before changing playback.",
                item.id,
            )
            return
        try:
            message = self.playback.operate(
                item, packet.action, packet.expectedRevision, self.item_service.now_ms()
            )
        except ValueError as exc:
            await self.send_result(client, False, "playback", str(exc), item.id)
            return
        if packet.action in ("next", "previous"):
            self.clear_playing_metadata(item)
        await self.broadcast_item(item)
        await self.send_result(client, True, "playback", message, item.id)

    def apply_field(
        self,
        current_item: WorldItem,
        key: str,
        value: Any,
        actor: tuple[str, str],
        *,
        protection: bool = False,
    ) -> tuple[bool, str | None]:
        """Validate and commit one field edit through the item type's own rules.

        Players' edits and item rules both come here. Returns whether the
        item's bounds changed and any feedback from the type; raises
        ValueError, leaving the item unchanged, when the value is refused.
        Protection locks and Stackable change only when `protection` says the
        caller is a player's own checked edit; rules never may.
        """
        if key in LOCK_BY_FIELD or key == "stackable":
            if not protection:
                raise ValueError("This setting can't be changed here.")
            before = AuthoredSnapshot.capture(current_item)
            if key == "stackable":
                set_stackable(current_item, value)
            else:
                set_lock(current_item, key, value, actor)
            commit_item_mutation(
                current_item,
                before,
                now_ms=self.item_service.now_ms(),
                actor=actor,
                force_revision=True,
            )
            return False, None
        if key.startswith("var:"):
            before = AuthoredSnapshot.capture(current_item)
            set_shown_variable(current_item, key.removeprefix("var:"), value)
            commit_item_mutation(
                current_item,
                before,
                now_ms=self.item_service.now_ms(),
                actor=actor,
                force_revision=True,
            )
            return False, None
        update_item = current_item.model_copy(deep=True)
        if key == "title":
            title = str(value).strip()
            if not title:
                raise ValueError("Title cannot be empty.")
            update_item.title = title[:80]
        edits_bounds = False
        if key != "title":
            incoming_params = {key: value}
            for dimension, start_field, endpoint_field in ITEM_DIMENSIONS:
                if dimension not in incoming_params:
                    continue
                edits_bounds = True
                size = incoming_params.pop(dimension)
                if type(size) is not int or not 1 <= size <= ITEM_SPAN_LIMIT:
                    raise ValueError(
                        f"Item dimensions must be whole numbers between 1 and {ITEM_SPAN_LIMIT}."
                    )
                endpoint = getattr(update_item, start_field) + size - 1
                setattr(update_item, endpoint_field, endpoint)
            if edits_bounds and not self._item_footprint_in_bounds(update_item):
                raise ValueError("The item footprint does not fit on the platforms.")
            next_params = {**update_item.params, **incoming_params}
            handler = get_item_type_handler(update_item.type)
            if key in ("useSound", "emitSound"):
                reference = str(value or "").strip()
                if reference.startswith("sound:"):
                    self.host.sound_library.validate_reference(
                        reference, continuous=key == "emitSound"
                    )
                elif reference.lower() not in (
                    "",
                    "none",
                    "off",
                ) and reference != current_item.params.get(
                    key, getattr(current_item, key)
                ):
                    raise ValueError("Choose this sound from the sound library.")
            next_params = handler.validate_update(update_item, next_params)
            validate_runtime = self._hooks(update_item.type).validate_update
            if validate_runtime is not None:
                validate_runtime(
                    self._services(current_item.type),
                    current_item,
                    update_item,
                    next_params,
                )
            update_item.params = next_params
        before = AuthoredSnapshot.capture(current_item)
        current_item.title = update_item.title
        if emit_reference(current_item) != emit_reference(update_item):
            self.playback.remove(current_item.id)
            self.clear_playing_metadata(update_item)
        committed = self._hooks(current_item.type).commit_update
        feedback = (
            committed(current_item, update_item) if committed is not None else None
        )
        current_item.params = update_item.params
        for field in END_COORDINATES:
            setattr(current_item, field, getattr(update_item, field))
        if current_item.carrierId and edits_bounds:
            self.item_service.resting_positions[current_item.id] = (
                current_item.x,
                current_item.y,
                current_item.z,
            )
        update_item = current_item
        commit_item_mutation(
            update_item,
            before,
            now_ms=self.item_service.now_ms(),
            actor=actor,
            force_revision=True,
        )
        return edits_bounds, feedback

    async def _handle_update(
        self, client: ClientConnection, packet: ItemUpdatePacket
    ) -> None:
        """Update an item after checking the caller's current permissions and its carrier."""

        send_result = partial(self.send_result, request_id=packet.requestId)
        update_item = self.items.get(packet.itemId)
        if not update_item:
            await send_result(client, False, "update", "Item not found.")
            return
        if update_item.carrierId not in (None, client.id):
            await send_result(
                client,
                False,
                "update",
                "Item is not available for editing.",
                update_item.id,
            )
            return
        if self._locked(client, update_item, "edit"):
            await send_result(client, False, "update", REFUSALS["edit"], update_item.id)
            return
        if not self._item_permission(client, update_item, "edit"):
            await send_result(
                client,
                False,
                "update",
                "Not authorized to edit this item.",
                update_item.id,
            )
            return
        if packet.fieldEdit.field in LOCK_BY_FIELD and not manages(
            update_item,
            client.user_id,
            self.client_has_permission(client, "item.edit.any"),
        ):
            await send_result(
                client,
                False,
                "update",
                "Only the issuer or an administrator can change this item's protection.",
                update_item.id,
            )
            return
        current_item = update_item
        try:
            value = resolve_edit(current_item, packet.fieldEdit)
        except ValueError as exc:
            await send_result(client, False, "update", str(exc), current_item.id)
            return
        key = packet.fieldEdit.field
        try:
            edits_bounds, feedback = self.apply_field(
                current_item,
                key,
                value,
                self._item_updated_actor(client),
                protection=True,
            )
        except ValueError as exc:
            await send_result(client, False, "update", str(exc), current_item.id)
            return
        update_item = current_item
        accepted_field = next(
            (
                row
                for row in projected_editor_fields(
                    update_item, self._build_item_display_values(update_item)
                )
                if row["id"] == key
            ),
            None,
        )
        result_message = f"Updated {update_item.title}."
        if feedback:
            result_message += f" {feedback}"
            if accepted_field:
                accepted_field["displayValue"] += f". {feedback}"
        await self.broadcast_item(update_item)
        self.request_state_save()
        await send_result(
            client,
            True,
            "update",
            result_message,
            update_item.id,
            accepted_field=accepted_field,
        )
        return

    @staticmethod
    def _item_type_label(item: WorldItem) -> str:
        """Return user-facing item type wording for chat/status strings."""

        return ITEM_TYPE_LABELS[item.type]

    async def send_item_text(
        self,
        item: WorldItem,
        message: str,
        *,
        exclude: ClientConnection | None = None,
        scope: str | None = None,
    ) -> None:
        """Deliver an item's use text to the players its scope reaches.

        Nearby reaches the listeners its use sound would reach. Region reaches
        players sharing a named region with the item, or nearby players when it
        is outside every region. Everyone reaches the whole grid.
        """
        if not message.strip():
            return
        packet = BroadcastChatMessagePacket(
            type="chat_message", message=message, system=True
        )
        scope = scope or "nearby"
        if scope == "everyone":
            await self.delivery.broadcast(packet, exclude=exclude)
            return
        recipients = self.host.world_acoustics.item_listeners(item)
        if scope == "region":
            x, y, z, _zone = self.get_sound_source(item)
            regions = self.host.region_service.at_position
            shared = {region.id for region in regions(x, y, z)}
            if shared:
                recipients = [
                    client
                    for client in self.clients.values()
                    if client.authenticated
                    and client.world_ready
                    and not client.revoked
                    and not client.session_replaced
                    and shared
                    & {region.id for region in regions(client.x, client.y, client.z)}
                ]
        await asyncio.gather(
            *(
                self.delivery.send(client, packet)
                for client in recipients
                if client is not exclude
            )
        )

    async def send_text_to(self, client: ClientConnection, message: str) -> None:
        """Send one line of item text to a single player."""
        if message.strip():
            await self.delivery.send(
                client,
                BroadcastChatMessagePacket(
                    type="chat_message", message=message, system=True
                ),
            )

    async def _play_item_use_sound(self, item: WorldItem) -> None:
        """Play the configured one-shot sound from the item's current location."""

        await self.play_item_sound(item, self._resolve_item_use_sound(item))

    @staticmethod
    def use_cooldown_ms(item: WorldItem) -> int:
        """The item's own use cooldown where it has one, or its type's."""
        own = item.params.get("useCooldownMs")
        if isinstance(own, int) and not isinstance(own, bool) and own >= 0:
            return own
        return get_item_use_cooldown_ms(item.type)

    async def play_item_sound(
        self, item: WorldItem, reference: str | None, volume: int = 100
    ) -> bool:
        """Play a one-shot sound from the item at a percent of its library volume.

        Returns whether the sound was found and played.
        """

        library = self.host.sound_library
        sound = library.resolve(reference) if reference else None
        if not sound:
            return False
        x, y, z, zone = self.get_sound_source(item)
        await self.delivery.broadcast(
            ItemUseSoundPacket(
                type="item_use_sound",
                itemId=item.id,
                sound=sound,
                x=x,
                y=y,
                z=z,
                acousticZoneId=zone,
                range=self.get_emit_range(item),
                gain=library.gain(reference or "", volume),
            )
        )
        return True

    @staticmethod
    def _resolve_item_use_sound(item: WorldItem) -> str | None:
        """Resolve one-shot use sound, preferring per-item param override."""

        param_sound = item.params.get("useSound")
        if isinstance(param_sound, str):
            token = param_sound.strip()
            if token:
                return token
            return None
        if isinstance(item.useSound, str) and item.useSound.strip():
            return item.useSound.strip()
        return None

    def _format_display_sound_name(self, value: object) -> str:
        """Return display-friendly sound token (file name only) for item property menus."""

        raw = str(value or "").strip()
        if not raw:
            return "none"
        if raw.lower() == "none":
            return "none"
        if raw.startswith("sound:"):
            resource = self.host.sound_library.find(raw.removeprefix("sound:"))
            return resource.name if resource else "missing sound"
        without_query = raw.split("?", 1)[0].split("#", 1)[0]
        segments = [segment for segment in without_query.split("/") if segment]
        return segments[-1] if segments else raw

    @staticmethod
    def _format_display_timestamp_ms(value: int) -> str:
        """Format epoch milliseconds to compact UTC text used in item property menus."""

        dt = datetime.fromtimestamp(value / 1000, tz=timezone.utc)
        return dt.strftime("%Y-%m-%d %H:%M")

    def _build_item_display_values(self, item: WorldItem) -> dict[str, str]:
        """Build server-authoritative item property display values for readonly/system fields."""

        carrier_label = "none"
        if item.carrierId:
            carrier = self.get_client_by_id(item.carrierId)
            carrier_label = carrier.nickname if carrier is not None else item.carrierId
        project = get_item_type_handler(item.type).project_display
        dimensions = project(item) if project is not None else {}
        return {
            "type": item.type,
            "x": str(item.x),
            "y": str(item.y),
            "z": str(item.z),
            "endX": str(item.endX if item.endX is not None else item.x),
            "endY": str(item.endY if item.endY is not None else item.y),
            "endZ": str(item.endZ if item.endZ is not None else item.z),
            **dimensions,
            "carrierId": carrier_label,
            "version": str(item.version),
            "createdBy": item.createdByName or item.createdBy,
            "updatedBy": item.updatedByName or item.updatedBy,
            "createdAt": self._format_display_timestamp_ms(item.createdAt),
            "updatedAt": self._format_display_timestamp_ms(item.updatedAt),
            **({"protection": describe_protection(item)} if item.protection else {}),
            **(
                {"quantity": str(item.quantity)}
                if item.stackable or item.quantity > 1
                else {}
            ),
            "capabilities": ", ".join(item.capabilities)
            if item.capabilities
            else "none",
            "useSound": self._format_display_sound_name(
                item.params.get("useSound", item.useSound)
            ),
            "emitSound": self._format_display_sound_name(
                item.params.get("emitSound", item.emitSound)
            ),
        }

    def runtime_projection(self, item: WorldItem) -> dict:
        """Sample package-owned state for outbound and acoustic projections."""
        project = self._hooks(item.type).project_item
        return project(item) if project is not None else {}

    def outbound_item(self, item: WorldItem) -> WorldItem:
        """Return one outbound item snapshot enriched with server-owned display values."""

        display = self._build_item_display_values(item)
        return item.model_copy(
            update={
                "display": display,
                "soundPlayback": self.sound_playback(item),
                "editorFields": projected_editor_fields(item, display),
                "inspectFields": inspect_fields(item, display),
                **self.runtime_projection(item),
            }
        )

    @staticmethod
    def _item_updated_actor(client: ClientConnection) -> tuple[str, str]:
        """Resolve `(actor_id, actor_name)` used in item update tracking fields."""

        actor_id = client.user_id or client.id
        actor_name = client.username or client.nickname or actor_id
        return actor_id, actor_name

    def creation_error(self, client: ClientConnection) -> str | None:
        """Use the same create permission and ownership limit for offers and writes."""
        if not self.client_has_permission(client, "item.create"):
            return "Not authorized to create items."
        limit = self.host.max_items_per_user
        if client.user_id and self._owned_item_count(client.user_id) >= limit:
            return f"You already own the maximum of {limit} items. Delete one before placing another."
        return None

    def _placement_error(self, client: ClientConnection) -> str | None:
        """Refuse to place a new item at the client's square from an incline.

        Checked only when placing, so command offers don't depend on where the
        player is standing.
        """
        if self.on_incline(client):
            return "Step off the incline to place items."
        return None

    def _owned_item_count(self, user_id: str) -> int:
        """Count items owned by one account, for `items.max_items_per_user`."""

        return sum(1 for item in self.items.values() if item.createdBy == user_id)

    @staticmethod
    def _owns_item(client: ClientConnection, item: WorldItem) -> bool:
        """Return whether the authenticated client is the creator/owner of an item."""

        if not client.user_id:
            return False
        return item.createdBy == client.user_id

    def _authenticated_client_for_user(self, user_id: str) -> ClientConnection | None:
        """Return the active authenticated connection for one account id."""

        return next(
            (
                client
                for client in self.clients.values()
                if client.authenticated and client.user_id == user_id
            ),
            None,
        )

    def _can_pickup_drop_item(self, client: ClientConnection, item: WorldItem) -> bool:
        """Return whether a client may receive or hand one item."""

        return self._item_permission(client, item, "pickup_drop")

    def _can_receive_carried_item(
        self, client: ClientConnection, item: WorldItem
    ) -> bool:
        """Return whether a client has a carrying slot for one transferred item.

        A stackable item that would merge into a stack they hold needs no slot.
        """

        carried_items = self.item_service.find_carried_items(client.id)
        if stack_for(item, carried_items) is not None:
            return True
        carried_count = sum(
            carried_item.id != item.id for carried_item in carried_items
        )
        return carried_count < self.host.max_carried_items

    def get_emit_range(self, item: WorldItem) -> int:
        """Return effective emit range for one item with sane bounds."""

        value = item.params.get("emitRange")
        if isinstance(value, (int, float)):
            emit_range = int(value)
            if emit_range > 0:
                return emit_range
        definition = get_item_definition(item.type)
        if isinstance(definition.emit_range, int) and definition.emit_range > 0:
            return definition.emit_range
        return 15

    def sound_playback(self, item: WorldItem) -> ItemSoundPlayback | None:
        """Project the current selected source, including the server playhead."""

        return self.playback.source(item, self.item_service.now_ms())

    async def refresh_sound_resources(self) -> None:
        """Publish playback and field labels after a library edit."""

        for item in list(self.items.values()):
            if emit_reference(item).startswith("sound:") or str(
                item.params.get("useSound", "")
            ).startswith("sound:"):
                if self.items.get(item.id) is item:
                    await self.broadcast_item(item)

    def clear_playing_metadata(self, item: WorldItem) -> None:
        """Ask the owning package to retire metadata for its previous playback source."""
        clear = self._hooks(item.type).clear_playing_metadata
        if clear is not None:
            clear(item)

    async def playback_source_failed(self, item: WorldItem, sequence: int) -> None:
        """Delegate verified failure handling to shared playback ownership."""
        await self.playback.source_failed(item, sequence)

    async def playback_duration_verified(
        self, item: WorldItem, sequence: int, duration: float
    ) -> None:
        """Delegate measured durations to the shared playback service."""
        await self.playback.duration_verified(item, sequence, duration)

    def has_listener_in_range(self, item: WorldItem) -> bool:
        """Use canonical indexed source admission before acquiring producer resources."""
        return self.host.world_acoustics.item_has_listener(item)

    def is_listener_in_range(self, client: ClientConnection, item: WorldItem) -> bool:
        """Share geometric admission with rendering, independently of instantaneous gain."""
        return self.host.world_acoustics.item_in_range(client, item)

    def get_sound_source(self, item: WorldItem) -> tuple[int, int, int, str]:
        """Publish the canonical source origin, including current carrier placement."""
        point = self.host.world_acoustics.item_source_point(item)
        return int(point.x), int(point.y), int(point.z), point.acoustic_zone_id

    def on_incline(self, client: ClientConnection) -> bool:
        """Return whether the client stands on an incline interior, off any floor."""

        return self.host.incline_service.position(client) is not None

    def item_is_on_client_square(
        self, item: WorldItem, client: ClientConnection
    ) -> bool:
        """Return whether one non-carried item shares the client's world cell."""

        if client.elevator_id is not None or self.on_incline(client):
            return False
        return self.item_service.item_occupies_position(
            item,
            x=client.x,
            y=client.y,
            z=client.z,
        )

    def validate_package_placement(
        self, item: WorldItem, geometry: PlatformService
    ) -> bool:
        """Apply a package's complete placement rule, returning whether it owns one."""
        validate = self._hooks(item.type).validate_placement
        if validate is None:
            return False
        validate(item, geometry)
        return True

    def _item_footprint_in_bounds(self, item: WorldItem) -> bool:
        """Return whether every occupied cell is inside the horizontal grid."""

        try:
            validate_item_bounds(item)
            if self.validate_package_placement(item, self.host.platform_service):
                return True
        except ValueError:
            return False
        bounds = item_bounds(item)
        if any(getattr(item, field) is not None for field in END_COORDINATES):
            return self.host.platform_service.covers_rectangle(
                item.x, item.y, bounds[3], bounds[4], item.z
            )
        return all(
            self.host.platform_service.contains(
                item.x + int(offset.get("x", 0)),
                item.y + int(offset.get("y", 0)),
                item.z,
            )
            for offset in item.occupiedOffsets
        )

    async def send_result(
        self,
        client: ClientConnection,
        ok: bool,
        action: Literal[
            "add",
            "duplicate",
            "pickup",
            "drop",
            "delete",
            "transfer",
            "hand",
            "use",
            "secondary_use",
            "playback",
            "named_action",
            "update",
        ],
        message: str,
        item_id: str | None = None,
        *,
        request_id: str | None = None,
        interaction: ItemInteractionView | None = None,
        accepted_field: dict | None = None,
    ) -> None:
        """Send a structured item action result to one client."""
        if ok and action == "use" and item_id is not None:
            await self.host.world_events.publish(
                WorldEvent("item_used", item_id, client.id)
            )
        if interaction is not None and item_id is not None:
            session_id = await self.item_sessions.open(
                client,
                item_id,
                interaction.sessionKind,
                requires_proximity=interaction.requiresProximity,
                accepts_interaction=True,
                renew=True,
            )
            await self.delivery.send(
                client,
                ItemInteractionResultPacket(
                    type="item_interaction_result",
                    itemId=item_id,
                    ok=session_id is not None,
                    close=session_id is None,
                    message="The item is no longer available here."
                    if session_id is None
                    else "",
                    view=interaction if session_id is not None else None,
                    sessionId=session_id,
                    sessionKind=interaction.sessionKind,
                ),
            )
            return
        await self.delivery.send(
            client,
            ItemActionResultPacket(
                type="item_action_result",
                ok=ok,
                action=action,
                message=message,
                itemId=item_id,
                requestId=request_id,
                acceptedField=accepted_field,
            ),
        )

    async def broadcast_item(self, item: WorldItem) -> None:
        """Broadcast a full item snapshot update to all connected clients."""

        await self.delivery.broadcast(
            ItemUpsertPacket(type="item_upsert", item=self.outbound_item(item))
        )
