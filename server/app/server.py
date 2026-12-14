"""Websocket signaling server for chat, presence, and item interactions."""

from __future__ import annotations

import argparse
import asyncio
import sys
from getpass import getpass
import ipaddress
import json
import logging
import os
import random
import re
import socket
import ssl
import time
import uuid
from pathlib import Path
from typing import Literal, cast
from urllib.parse import parse_qs, urlsplit, urlunsplit

from pydantic import ValidationError
from websockets.asyncio.server import ServerConnection, serve
from websockets.datastructures import Headers, MultipleValuesError
from websockets.http11 import Request as HttpRequest, Response as HttpResponse
from websockets.typing import Origin

from . import builder_list, command_palette
from .auth_service import AuthError, AuthService
from .teleport_targets import TeleportTargetRuntime, TeleportTargetCallbacks
from .user_context_actions import UserContextActions
from .builder_context_actions import BuilderContextActions
from .media_authorization import MediaAuthorization, TOKEN_TTL_SECONDS
from .names import (
    TEXT_POLICY,
    normalize_username,
)
from . import effect_editor
from .world_readouts import (
    entry as readout_entry,
    item_choices,
    readout,
    project_arrival,
)
from .acoustic_zones import (
    acoustic_point,
    fractional_position,
    client_acoustic_zone_id,
    floor_acoustic_zone_id,
)
from .voice_acoustics import VoiceAcoustics
from .region_service import RegionService
from .travelator_service import TravelatorService
from .world_playlists import WorldPlaylists
from .world_acoustics import WorldAcoustics
from .acoustic_environments import ENVIRONMENT_EVENTS
from .transient_acoustics import TransientAcoustics
from .travelator_runtime import TravelatorRuntime
from .elevator_runtime import ElevatorCallbacks, ElevatorRuntime
from .elevator_service import ElevatorService
from .protocol_models.spaces import (
    ElevatorSelectStopPacket,
    ElevatorStatusPacket,
    ElevatorUsePacket,
)
from .incline_service import (
    InclineService,
)
from .movement import FACING_LABELS
from .movement_runtime import MovementRuntime, MovementServices
from .session_admission import AdmissionServices, SessionAdmission
from .locate import locate
from .protocol_models.builder import InclineRemovePacket, InclineUpsertPacket
from .protocol_models.builder import (
    ChannelRemovePacket,
    ChannelUpsertPacket,
    RegionRemovePacket,
    RegionUpsertPacket,
)
from .channel_routing import ChannelRouting
from .platform_service import PlatformService
from .protocol_models.builder import (
    PlatformAddPacket,
    PlatformUpdatePacket,
    PlatformDeletePacket,
    PlatformUpsertPacket,
    PlatformRemovePacket,
)
from .ambiance_service import AmbianceService
from .channel_service import ChannelService
from .builder_catalog import builder_catalog, builder_menu
from .checkpoint_ui import checkpoint_ui, project_preview, project_summary
from .client import ClientConnection, RateLimitName
from .config import (
    DEFAULT_HEARING_RADIUS,
    RateLimitsConfigSection,
    load_config,
    resolve_storage_paths,
)
from .runtime_tasks import RuntimeTasks
from .server_lifecycle import stop_server
from .world_events import WorldEvents
from .world_runtime_events import WorldRuntimeEvents
from .proximity import Proximity
from .delivery import Delivery, Transport, WebsocketTransport
from .item_catalog import (
    ITEM_TYPE_EDITABLE_PROPERTIES,
    ITEM_TYPE_LABELS,
    ITEM_TYPE_PROPERTY_METADATA,
    get_item_interaction_metadata,
    ITEM_TYPE_SEQUENCE,
    ITEM_TYPE_TOOLTIPS,
    get_item_definition,
    get_item_global_properties,
)
from .item_presets import preset_offers
from .item_templates import invalid_template_result
from .item_runtime import ItemRuntime
from .item_service import ItemService
from . import sound_library_actions
from .sound_library import DEFAULT_UPLOAD_BYTES, SoundLibrary, SoundLibraryRequest
from .world_state import CheckpointError, PAGE_SIZE, WorldStateStore
from .world_restore import incline_landings, public_world, reconcile_world_restore
from .world_gate import WorldMutationGate
from .packet_handlers import PacketHandlers
from .chat_submission import is_private_command
from .domains.chat import ChatDomain, ChatServices
from .domains.grid_settings import GridSettingsDomain, GridSettingsServices
from .domains.administration import AdministrationDomain, AdministrationServices
from .domains.builder import BuilderDomain
from .domains.builder_services import BuilderServices
from .protocol_models.audio import WorldSoundPacket
from .protocol_models.builder import (
    CheckpointActionPacket,
    CheckpointResultPacket,
    CheckpointPreview,
    CheckpointSummary,
    StructureRemovePacket,
    StructureUpsertPacket,
)
from .protocol_models.chat import (
    BroadcastChatMessagePacket,
    ChatSubmitResultPacket,
)
from .protocol_models.commands import (
    CommandMenuRequestPacket,
    CommandTextRequestPacket,
    CommandAccessPacket,
)
from .protocol_models.effects import EffectEditorPacket
from .protocol_models.envelope import ClientPacket
from .protocol_models.envelope import CLIENT_PACKET_ADAPTER
from .protocol_models.context_actions import ContextActionPacket, ContextActionsRequest
from .protocol_models.items import (
    ItemAddPacket,
    ItemDuplicatePacket,
    ItemDeletePacket,
    ItemUpdatePacket,
    ItemUpsertPacket,
    ItemRemovePacket,
    WorldItem,
)
from .protocol_models.player import (
    LocatePacket,
    BroadcastPositionPacket,
    WorldReadoutPacket,
    PingPacket,
    PongPacket,
    TeleportToPacket,
    TeleportTransitionPacket,
)
from .protocol_models.session import (
    AuthPermissionsPacket,
    SessionReplacedPacket,
    GridBrandingPacket,
    AuthResultPacket,
    AuthResumePacket,
    LiveKitTokenPacket,
    LiveKitTokenRequestPacket,
    LiveKitUnavailablePacket,
    RemoteUser,
    UserLeftPacket,
    WelcomeReadyPacket,
    WelcomePacket,
    WorldRestoredPacket,
)
from .protocol_models.spaces import WallStructure
from .protocol_models.audio import VoiceSpeakingPacket, WorldSoundInterestPacket
from .network_security import normalize_origin
from .structure_service import StructureService
from .door_runtime import DoorRuntime
from .protocol_models.builder import (
    BuilderAuthoringResultPacket,
    DoorActionsPacket,
    ElevatorRemovePacket,
    ElevatorUpsertPacket,
)
from .protocol_models.player import BroadcastTeleportCompletePacket
from .protocol_models.spaces import WallDoor
from .ui_metadata import (
    admin_menu_actions,
    ITEM_MANAGEMENT_ACTION_DEFINITIONS,
)
from .version import load_release_versions
from .grid_settings import GridSettings
from .protocol_models.commands import GridSettingsPacket, GridSettingsResultPacket

LOGGER = logging.getLogger("chgrid.server")
PACKET_LOGGER = logging.getLogger("chgrid.server.packet")
SYSTEM_RANDOM = random.SystemRandom()
MAX_ACTIVE_PIANO_KEYS_PER_CLIENT = 12
CHAT_DELIVERY_POLICY = {
    "acknowledgementTimeoutMs": 10_000,
    "acknowledgementTimeoutMessage": (
        "The grid did not confirm delivery. Your draft was kept. Check chat history before retrying."
    ),
}
PIANO_RECORDING_MAX_MS = 30_000
PIANO_RECORDING_MAX_EVENTS = 4096
POSITION_PERSIST_DEBOUNCE_MS = 5_000
LAST_SEEN_PERSIST_DEBOUNCE_MS = 30_000
ITEM_CHANGE_RATE_LIMIT_MESSAGE = (
    "You are changing items too quickly. Please wait a moment."
)
RADIO_METADATA_POLL_INTERVAL_S = 10.0
RADIO_METADATA_TIMEOUT_S = 6.0
RADIO_METADATA_MAX_CONCURRENCY = 4
CLOCK_ANNOUNCE_POLL_INTERVAL_S = 1.0
FLOOR_DEFINITIONS: tuple[dict[str, str | int], ...] = (
    {"id": "ground", "name": "Ground floor", "z": 0},
    {"id": "second", "name": "Second floor", "z": 40},
)
FLOOR_ELEVATIONS = frozenset(int(floor["z"]) for floor in FLOOR_DEFINITIONS)
AUTH_SESSION_COOKIE_NAME = "chgrid_session_token"
AUTH_SESSION_COOKIE_MAX_AGE_SECONDS = 14 * 24 * 60 * 60
AUTH_SESSION_COOKIE_SET_PATH = "auth/session/set"
AUTH_SESSION_COOKIE_CLEAR_PATH = "auth/session/clear"
AUTH_SESSION_COOKIE_CHECK_PATH = "auth/session/check"
WEBSOCKET_PATH = "ws"
AUTH_SESSION_COOKIE_CLIENT_HEADER = "X-Chgrid-Auth-Client"


class SignalingServer:
    """Coordinates websocket clients, signaling, and authoritative item actions."""

    def __init__(
        self,
        host: str,
        port: int,
        ssl_cert: str | None,
        ssl_key: str | None,
        auth_db_path: Path | None = None,
        auth_token_hash_secret: str | None = None,
        password_min_length: int = 8,
        password_max_length: int = 32,
        username_min_length: int = 2,
        username_max_length: int = 32,
        max_message_size: int = 2_000_000,
        state_file: Path | None = None,
        grid_size: int = 41,
        hearing_radius: float = DEFAULT_HEARING_RADIUS,
        structure_presets: dict[str, dict[str, object]] | None = None,
        state_save_debounce_ms: int = 200,
        state_save_max_delay_ms: int = 1000,
        host_origin: str | None = None,
        base_path: str = "/",
        grid_name: str = "Chat Grid",
        welcome_message: str = "",
        livekit_url: str | None = None,
        livekit_api_key: str | None = None,
        livekit_api_secret: str | None = None,
        livekit_room_name: str = "chatgrid",
        *,
        transport: Transport | None = None,
        max_carried_items: int = 50,
        max_items_per_user: int = 500,
        rate_limits: RateLimitsConfigSection | None = None,
        ambiance_sounds_dir: Path | None = None,
        footstep_sounds_dir: Path | None = None,
        start_square: tuple[int, int, int] | None = None,
        motd: str = "",
        max_sound_upload_bytes: int = DEFAULT_UPLOAD_BYTES,
    ):
        """Initialize runtime state, TLS context, and item service."""

        self.host = host
        self.port = port
        self.max_message_size = max_message_size
        self._ssl_context = self._build_ssl_context(ssl_cert, ssl_key)
        self.clients: dict[ServerConnection, ClientConnection] = {}
        self.authenticated_clients: dict[ServerConnection, ClientConnection] = {}
        self._world_tasks = RuntimeTasks()
        self.delivery = Delivery(transport or WebsocketTransport(), self.clients)
        resolved_auth_db_path = auth_db_path or Path.cwd() / "runtime" / "chatgrid.db"
        auth_secret = (
            auth_token_hash_secret.strip()
            if auth_token_hash_secret is not None
            else os.getenv("CHGRID_AUTH_SECRET", "").strip()
        )
        if not auth_secret:
            raise ValueError("CHGRID_AUTH_SECRET is required.")
        self.grid_size = max(1, grid_size)
        self.hearing_radius = hearing_radius
        if max_carried_items <= 0:
            raise ValueError("max_carried_items must be greater than zero.")
        self.max_carried_items = max_carried_items
        if max_items_per_user <= 0:
            raise ValueError("max_items_per_user must be greater than zero.")
        self.max_items_per_user = max_items_per_user
        limits = rate_limits or RateLimitsConfigSection()
        self.rate_limits: dict[RateLimitName, tuple[int, int]] = {
            "chat": (limits.chat_messages, limits.chat_window_ms),
            "piano": (limits.piano_notes, limits.piano_window_ms),
            "item_changes": (limits.item_changes, limits.item_window_ms),
            "item_updates": (limits.item_updates, limits.item_update_window_ms),
            "speaking": (limits.speaking_reports, limits.speaking_window_ms),
        }
        self.world_store = WorldStateStore(state_file)
        settings_file = (
            state_file.with_name("grid_settings.json")
            if state_file and self.world_store.active_directory is not None
            else None
        )
        blob_dir = state_file.parent / "sound-files" if state_file else None
        state_file = self.world_store.active_state_file()
        self._world_gate = WorldMutationGate()
        self.platform_service = PlatformService(
            state_file=state_file.with_name("platforms.json") if state_file else None,
            grid_size=self.grid_size,
            sounds_dir=footstep_sounds_dir,
            start_square=start_square,
        )
        self.item_service = ItemService(
            state_file=state_file, geometry=self.platform_service
        )
        self.incline_service = InclineService(
            state_file=state_file.with_name("inclines.json") if state_file else None,
            geometry=self.platform_service,
        )
        structure_state_file = (
            state_file.with_name("structures.json") if state_file else None
        )
        self.structure_service = StructureService(
            state_file=structure_state_file,
            grid_size=self.grid_size,
            presets=structure_presets or {},
            geometry=self.platform_service,
            reachable_edges=self.incline_service.endpoint_edges,
        )
        self.channel_service: ChannelService = ChannelService(
            state_file=state_file.with_name("channels.json") if state_file else None
        )
        self.region_service = RegionService(
            state_file=state_file.with_name("regions.json") if state_file else None,
            grid_size=grid_size,
            floor_elevations=FLOOR_ELEVATIONS,
            geometry=self.platform_service,
        )
        ambiance_state_file = (
            state_file.with_name("ambiances.json") if state_file else None
        )
        self.ambiance_service = AmbianceService(
            state_file=ambiance_state_file,
            grid_size=self.grid_size,
            sounds_dir=ambiance_sounds_dir,
            geometry=self.platform_service,
        )
        self.sound_library = SoundLibrary(
            state_file=state_file.with_name("sounds.json") if state_file else None,
            blob_dir=blob_dir if state_file is not None else None,
            builtin_ambiances={
                entry.id: (entry.title, entry.url)
                for entry in self.ambiance_service.ambiance_types
            },
            max_upload_bytes=max_sound_upload_bytes,
            chunk_bytes=max(0, (self.max_message_size - 512) * 3 // 4),
        )
        self.ambiance_service.validate_library_sound = (
            self.sound_library.validate_ambiance
        )
        self.travelator_service = TravelatorService(
            state_file=state_file.with_name("travelators.json") if state_file else None,
            geometry=self.platform_service,
        )
        self.elevator_service = ElevatorService(
            state_file=state_file.with_name("elevators.json") if state_file else None,
            geometry=self.platform_service,
        )
        self.world_store.bind_services(
            self.item_service,
            self.structure_service,
            self.ambiance_service,
            self.region_service,
            self.platform_service,
            self.travelator_service,
            self.incline_service,
            self.sound_library,
            self.elevator_service,
            self.channel_service,
        )
        self.world_events = WorldEvents()
        self.proximity = Proximity()
        self.auth_service = AuthService(
            db_path=resolved_auth_db_path,
            token_hash_secret=auth_secret,
            password_min_length=password_min_length,
            password_max_length=password_max_length,
            username_min_length=username_min_length,
            username_max_length=username_max_length,
        )
        try:
            self.item_runtime = ItemRuntime(self)
        except BaseException:
            try:
                self.auth_service.close()
            except Exception:
                LOGGER.exception(
                    "authorization storage close failed during constructor rollback"
                )
            raise
        self.elevator_runtime = ElevatorRuntime(
            self.elevator_service,
            ElevatorCallbacks(
                iter_clients=lambda: self.clients.values(),
                delivery=self.delivery,
                request_state_save=self._request_state_save,
                persist_client_position=lambda client: self._persist_client_position(
                    client, force=True
                ),
                sync_carried=self.item_runtime.sync_carried_items,
                now_ms=self.item_service.now_ms,
                floor_name=lambda x, y, z: self._floor_name(x, y, z),
                landing_position=self.platform_service.landing_position,
                fallback_spawn=self.platform_service.spawn,
                can_use=lambda client: self._client_has_permission(client, "item.use"),
            ),
        )
        self.world_playlists = WorldPlaylists(self)
        self.item_runtime.playback.tick_world = self.world_playlists.tick
        self.runtime_events = WorldRuntimeEvents(self)
        self.delivery.committed_observer = self.runtime_events.observe
        self.teleport_targets = TeleportTargetRuntime(
            TeleportTargetCallbacks(
                delivery=self.delivery,
                platforms=self.platform_service,
                teleport=self.item_runtime.teleport,
                get_user=self._find_by_id,
                get_item=lambda item_id: self.items.get(item_id),
                incline_landing=self.incline_service.recovery_landing,
            )
        )
        self.movement: MovementRuntime = MovementRuntime(
            MovementServices(
                delivery=self.delivery,
                platform_service=self.platform_service,
                incline_service=self.incline_service,
                structure_service=self.structure_service,
                travelator_service=self.travelator_service,
                sound_library=self.sound_library,
                tasks=self._world_tasks,
                gate=self._world_gate,
                now_ms=lambda: self.item_service.now_ms(),
                is_live=lambda client: self.clients.get(client.websocket) is client,
                is_teleporting=lambda client: self.item_runtime.is_teleporting(client),
                persist_position=lambda client, **options: (
                    self._persist_client_position(client, **options)
                ),
                observe_travelator=lambda client, now_ms: (
                    self.travelator_runtime.observe(client, now_ms)
                ),
                sync_carried=lambda client: self.item_runtime.sync_carried_items(
                    client
                ),
            )
        )
        self.travelator_runtime = TravelatorRuntime(
            self.travelator_service,
            clients=lambda: self.clients.values(),
            now_ms=self.item_service.now_ms,
            eligible=lambda client: (
                self.clients.get(client.websocket) is client
                and client.world_ready
                and not client.revoked
                and client.elevator_id is None
                and self.incline_service.position(client) is None
                and not self.item_runtime.is_teleporting(client)
            ),
            advance=self.movement.advance_travelator,
            publish=self.movement.publish_boarding,
            gate=self._world_gate,
        )
        self.instance_id = str(uuid.uuid4())
        self.release = load_release_versions()
        self.server_version = self.release.server
        self.host_origin = (
            normalize_origin(host_origin, field_name="host origin")
            if host_origin
            else None
        )
        self.trusted_proxy_host = os.getenv("CHGRID_TRUSTED_PROXY_HOST", "").strip()
        self.base_path = self._normalize_base_path(base_path)
        self.grid_settings = GridSettings(
            settings_file,
            self.platform_service,
            grid_name=str(grid_name),
            welcome_message=welcome_message,
            motd=motd,
            start_square=start_square,
        )
        self._apply_grid_settings()
        # The saved start square can override the configured one.
        if self.item_runtime.recover_orphaned():
            self.item_service.save_state()
        self._world_handlers = PacketHandlers()
        settings_domain = GridSettingsDomain(
            GridSettingsServices(
                settings=self.grid_settings,
                delivery=self.delivery,
                refresh_permissions=self._refresh_client_permissions,
                can_edit=lambda client: self._client_has_permission(
                    client, "server.manage_settings"
                ),
                storage_available=lambda: (
                    not (
                        self.world_store.original_state_file
                        and self.grid_settings.path is None
                    )
                ),
                apply_settings=self._apply_grid_settings,
                publish_branding=self._publish_grid_branding,
            )
        )
        self._world_handlers.register(
            GridSettingsPacket, settings_domain.handle, owner="grid_settings"
        )
        AdministrationDomain(
            AdministrationServices(
                auth=self.auth_service,
                delivery=self.delivery,
                clients=lambda: self.clients.values(),
                refresh_permissions=self._refresh_client_permissions,
                has_permission=self._client_has_permission,
                sync_permissions=self._sync_permissions_for_user_ids,
                revoke_connections=self._revoke_user_connections,
                items=self.item_runtime,
            )
        ).register(self._world_handlers)
        self.chat = ChatDomain(
            ChatServices(
                auth=self.auth_service,
                delivery=self.delivery,
                roster=lambda: self.clients.values(),
                reserved=lambda: {
                    **self.clients,
                    **self.authenticated_clients,
                }.values(),
                has_permission=lambda client, key: self._client_has_permission(
                    client, key
                ),
                consume=lambda client, budget: self._consume_rate_limit(client, budget),
                release=lambda: self.release,
                events=self.world_events,
                motd=lambda: self.motd,
            )
        )
        self.user_context_actions = UserContextActions(
            delivery=self.delivery,
            teleport=self.teleport_targets,
            chat=self.chat,
            has_permission=self._client_has_permission,
        )
        self.builder_context_actions = BuilderContextActions(
            delivery=self.delivery,
            server=self,
        )
        self._world_handlers.register(
            ContextActionsRequest,
            self.user_context_actions.project,
            owner="context_actions",
        )
        self._world_handlers.register(
            ContextActionPacket,
            self._apply_context_action,
            owner="context_actions",
        )
        self.chat.register(self._world_handlers)
        self.world_events.subscribe(
            "item_rules", ("public_chat",), self.item_runtime.rules.chat_heard
        )
        self.movement.register(self._world_handlers)
        self.admission = SessionAdmission(
            AdmissionServices(
                auth=self.auth_service,
                delivery=self.delivery,
                gate=self._world_gate,
                platforms=self.platform_service,
                clients=lambda: self.clients,
                authenticated=lambda: self.authenticated_clients,
                now_ms=lambda: self.item_service.now_ms(),
                client_ip=lambda client: self._client_ip(client),
                auth_policy=lambda: self._auth_policy(),
                branding=lambda: (
                    self.grid_name,
                    self.welcome_message,
                    self.release,
                    self.instance_id,
                ),
                nickname_taken=lambda nickname, client_id: self.chat.nickname_taken(
                    nickname, exclude_client_id=client_id
                ),
                refresh_permissions=lambda client: self._refresh_client_permissions(
                    client
                ),
                has_permission=lambda client, key: self._client_has_permission(
                    client, key
                ),
                admin_menu_actions=lambda client: (
                    self._build_admin_menu_actions_for_client(client)
                ),
                revoke_media=lambda client: self.media_authorization.change(
                    client.id, None, client.media_token_expires_at
                ),
                persist_position=lambda client, **options: (
                    self._persist_client_position(client, **options)
                ),
                persist_last_seen=lambda client, **options: (
                    self._persist_client_last_seen(client, **options)
                ),
                world_snapshot=lambda client: self._welcome_packet(client),
                bind_inventory=lambda client: self.item_runtime.bind_inventory(client),
                publish_inventory=lambda client, inventory_ids: (
                    self.item_runtime.publish_inventory(client, inventory_ids)
                ),
                expire_doors=lambda: self.door_runtime.expire(),
                connected=lambda client: self.runtime_events.connected(client),
                send_media_token=lambda client: self._send_livekit_token(client),
                disconnect=lambda client: self._disconnect_client(client),
                close_with_auth_failure=lambda client, message: (
                    self._close_with_auth_failure(client, message)
                ),
            )
        )
        self.livekit_url = (livekit_url or "").strip()
        self.livekit_api_key = (livekit_api_key or "").strip()
        self.livekit_api_secret = (livekit_api_secret or "").strip()
        self.livekit_room_name = livekit_room_name.strip() or "chatgrid"
        self.media_authorization = MediaAuthorization(
            self.livekit_url,
            self.livekit_api_key,
            self.livekit_api_secret,
            self.livekit_room_name,
        )
        livekit_values = (
            self.livekit_url,
            self.livekit_api_key,
            self.livekit_api_secret,
        )
        if any(livekit_values) and not all(livekit_values):
            raise ValueError("LiveKit requires url, API key, and API secret.")
        self.auth_session_cookie_name = self._session_cookie_name_for_base_path(
            self.base_path
        )
        self.websocket_path = self._base_path_join(WEBSOCKET_PATH)
        self.auth_session_cookie_set_path = self._base_path_join(
            AUTH_SESSION_COOKIE_SET_PATH
        )
        self.auth_session_cookie_clear_path = self._base_path_join(
            AUTH_SESSION_COOKIE_CLEAR_PATH
        )
        self.auth_session_cookie_check_path = self._base_path_join(
            AUTH_SESSION_COOKIE_CHECK_PATH
        )
        self.state_save_debounce_ms = max(1, int(state_save_debounce_ms))
        self.state_save_max_delay_ms = max(
            self.state_save_debounce_ms, int(state_save_max_delay_ms)
        )
        self._pending_state_save_handle: asyncio.TimerHandle | None = None
        self._pending_state_save_started_at: float | None = None
        self._last_position_persist_ms_by_user: dict[str, int] = {}
        self._last_seen_persist_ms_by_user: dict[str, int] = {}
        self.door_runtime = DoorRuntime(
            self.structure_service,
            now_ms=self.item_service.now_ms,
            publish=self._publish_door_wall,
            notify=self.delivery.send,
            sound=self._play_door_sound,
        )
        self.builder_domain = BuilderDomain(
            BuilderServices(
                delivery=self.delivery,
                platform_service=self.platform_service,
                structure_service=self.structure_service,
                channel_service=self.channel_service,
                region_service=self.region_service,
                ambiance_service=self.ambiance_service,
                travelator_service=self.travelator_service,
                incline_service=self.incline_service,
                elevator_service=self.elevator_service,
                elevator_runtime=self.elevator_runtime,
                sound_library=self.sound_library,
                door_runtime=self.door_runtime,
                grid_size=self.grid_size,
                clients=lambda: self.clients.values(),
                items=lambda: self.items,
                resting_positions=lambda: self.item_service.resting_positions,
                validate_item_placement=self.item_runtime.validate_package_placement,
                active_teleports=lambda: bool(
                    self.item_runtime.teleport.active_client_ids
                ),
                can_edit=self._client_has_permission,
                consume=lambda client, budget: self._consume_rate_limit(client, budget),
                save=self._request_state_save,
                persist_position=lambda client: self._persist_client_position(
                    client, force=True
                ),
                sync_carried=self.item_runtime.sync_carried_items,
                publish_wall=self._publish_door_wall,
            )
        )
        self.builder_domain.register(self._world_handlers)
        self._world_handlers.register(
            ElevatorUsePacket, self._elevator_use, owner="elevators"
        )
        self._world_handlers.register(
            ElevatorSelectStopPacket, self._elevator_select_stop, owner="elevators"
        )
        self._door_action_snapshots: dict[str, list[dict]] = {}
        self.delivery.register_ordered_projection(
            (ItemUpsertPacket, ItemRemovePacket, WorldRestoredPacket),
            self._project_command_access,
        )
        self.delivery.register_ordered_projection(
            (
                BroadcastPositionPacket,
                BroadcastTeleportCompletePacket,
                ElevatorStatusPacket,
                ElevatorUpsertPacket,
                ElevatorRemovePacket,
                StructureUpsertPacket,
                StructureRemovePacket,
                PlatformUpsertPacket,
                PlatformRemovePacket,
                InclineUpsertPacket,
                InclineRemovePacket,
                WorldRestoredPacket,
            ),
            self._project_door_actions,
        )
        self.delivery.register_ordered_projection(
            (
                BroadcastPositionPacket,
                WelcomePacket,
                WorldRestoredPacket,
                ItemUpsertPacket,
                ItemRemovePacket,
                TeleportTransitionPacket,
            ),
            lambda actor, event: project_arrival(self, actor, event),
        )
        self.delivery.register_projection(
            (
                BroadcastPositionPacket,
                ItemUpsertPacket,
                ItemRemovePacket,
                TeleportTransitionPacket,
                AuthPermissionsPacket,
                WorldRestoredPacket,
                SessionReplacedPacket,
            ),
            self.item_runtime.item_sessions.project,
        )
        self.delivery.register_ordered_projection(
            (
                BroadcastPositionPacket,
                BroadcastTeleportCompletePacket,
                PlatformUpsertPacket,
                PlatformRemovePacket,
                InclineUpsertPacket,
                InclineRemovePacket,
                WorldRestoredPacket,
            ),
            self.movement.project_policy,
        )
        self.voice_acoustics = VoiceAcoustics(self)
        self.channel_routing: ChannelRouting = ChannelRouting(self)
        self.world_acoustics: WorldAcoustics = WorldAcoustics(self)
        self.transient_acoustics = TransientAcoustics(self)
        self.delivery.prepare_projection = self._prepare_audio_projection
        self.delivery.register_transform(
            TransientAcoustics.EVENTS,
            self.transient_acoustics.decorate,
            self.transient_acoustics.delivery_result,
            recipients=self.transient_acoustics.recipients,
        )
        self.delivery.register_ordered_projection(
            (WelcomePacket,),
            self.transient_acoustics.project_cleanup,
        )
        self.delivery.register_ordered_projection(
            WorldAcoustics.EVENTS, self.world_acoustics.project
        )
        self.delivery.register_ordered_projection(
            (
                WelcomePacket,
                BroadcastPositionPacket,
                BroadcastTeleportCompletePacket,
                StructureUpsertPacket,
                StructureRemovePacket,
                ItemUpsertPacket,
                ItemRemovePacket,
                ElevatorStatusPacket,
                ElevatorUpsertPacket,
                ElevatorRemovePacket,
                AuthPermissionsPacket,
                UserLeftPacket,
                WorldRestoredPacket,
            )
            + ENVIRONMENT_EVENTS,
            self.voice_acoustics.project,
        )
        self.delivery.register_ordered_projection(
            (
                WelcomePacket,
                BroadcastPositionPacket,
                BroadcastTeleportCompletePacket,
                StructureUpsertPacket,
                StructureRemovePacket,
                ItemUpsertPacket,
                ItemRemovePacket,
                ElevatorStatusPacket,
                AuthPermissionsPacket,
                UserLeftPacket,
                WorldRestoredPacket,
                ChannelUpsertPacket,
                ChannelRemovePacket,
                RegionUpsertPacket,
                RegionRemovePacket,
            ),
            self.channel_routing.project,
        )

    def _prepare_audio_projection(self, event: object) -> None:
        self.world_playlists.prepare(event)
        self.channel_routing.commit(event)
        if self.world_acoustics.commit(event):
            self.voice_acoustics.commit(event)
            self.transient_acoustics.commit(event)

    def _reset_projected_ownership(self, client: ClientConnection) -> None:
        client.projected_owned_items = {
            item.id
            for item in self.item_service.all_items()
            if item.createdBy == client.user_id
        }

    def _project_command_access(
        self, client: ClientConnection, event: object
    ) -> CommandAccessPacket | None:
        """Refresh grants when a restore or change of ownership crosses the item quota."""
        if not client.user_id or not client.world_ready:
            return None
        if isinstance(event, WorldRestoredPacket):
            self._reset_projected_ownership(client)
        elif isinstance(event, (ItemUpsertPacket, ItemRemovePacket)):
            owned = client.projected_owned_items
            was_full = len(owned) >= self.max_items_per_user
            key = event.item.id if isinstance(event, ItemUpsertPacket) else event.itemId
            # An item that left with an offline holder still exists and counts.
            item = next((i for i in self.item_service.all_items() if i.id == key), None)
            if item and item.createdBy == client.user_id:
                owned.add(key)
            else:
                owned.discard(key)
            if was_full == (len(owned) >= self.max_items_per_user):
                return None
        else:
            return None
        return CommandAccessPacket(
            commandAccess=command_palette.command_access(self, client)
        )

    async def _elevator_use(
        self, client: ClientConnection, packet: ElevatorUsePacket
    ) -> None:
        await self.elevator_runtime.handle_use(
            client, packet.elevatorId, packet.secondary
        )

    async def _apply_context_action(
        self, actor: ClientConnection, packet: ContextActionPacket
    ) -> None:
        """Route user and World Builder actions to their authoritative handlers."""
        if packet.targetKind == "builder":
            await self.builder_context_actions.apply(actor, packet)
        else:
            await self.user_context_actions.apply(actor, packet)

    async def _elevator_select_stop(
        self, client: ClientConnection, packet: ElevatorSelectStopPacket
    ) -> None:
        await self.elevator_runtime.select_stop(
            client, packet.elevatorId, packet.stopId
        )

    def _project_door_actions(
        self, client: ClientConnection, event: object
    ) -> DoorActionsPacket | None:
        """Push nearby choices after their canonical position or authored event changes."""
        if not client.authenticated:
            return None
        if (
            isinstance(
                event, (BroadcastPositionPacket, BroadcastTeleportCompletePacket)
            )
            and event.id != client.id
        ):
            return None
        targets = self.door_runtime.available_actions(client)
        elevators = self.elevator_runtime.available_actions(client)
        snapshot = [*targets, *(e.model_dump() for e in elevators)]
        if self._door_action_snapshots.get(client.id, []) == snapshot:
            return None
        self._door_action_snapshots[client.id] = snapshot
        return DoorActionsPacket(targets=targets, elevators=elevators)

    async def _publish_door_wall(self, wall: WallStructure) -> None:
        """Save and broadcast one authoritative wall after a door transition."""

        self._request_state_save()
        await self.delivery.broadcast(
            StructureUpsertPacket(
                type="structure_upsert",
                structure=builder_list.public_wall(self.structure_service, wall),
            )
        )

    async def _play_door_sound(
        self,
        wall: WallStructure,
        door: WallDoor,
        opened: bool,
        actor: ClientConnection,
    ) -> None:
        """Emit a doorway sample that each listener hears from their adjacent side.

        Others hear it at the door's own elevation. The actor may operate a door
        at an incline's endpoint edge from a full rise away, so they hear the
        same doorway at their own elevation and acoustic zone.
        """

        x, y = wall.edge_position(door.offset)
        sound = WorldSoundPacket(
            type="world_sound",
            sound="/sounds/door_open.ogg" if opened else "/sounds/door_close.ogg",
            x=x,
            y=y,
            z=door.z,
            acousticZoneId=floor_acoustic_zone_id(door.z),
            doorOrientation=wall.orientation,
        )
        await self.delivery.send(
            actor,
            sound.model_copy(
                update={
                    "z": self.incline_service.spatial_position(actor)[2],
                    "acousticZoneId": client_acoustic_zone_id(actor),
                }
            ),
        )
        await self.delivery.broadcast(sound, exclude=actor)

    @property
    def livekit_enabled(self) -> bool:
        """Return whether complete LiveKit credentials are configured."""

        return bool(
            self.livekit_url and self.livekit_api_key and self.livekit_api_secret
        )

    def _generate_livekit_token(self, client: ClientConnection) -> str:
        """Create a short-lived LiveKit token for one authenticated client."""

        from datetime import timedelta

        from livekit import api

        return (
            api.AccessToken(self.livekit_api_key, self.livekit_api_secret)
            .with_ttl(timedelta(seconds=TOKEN_TTL_SECONDS))
            .with_identity(client.id)
            .with_name(client.nickname)
            .with_grants(
                api.VideoGrants(
                    room_join=True,
                    room=self.livekit_room_name,
                    can_publish=self._client_has_permission(client, "voice.send"),
                    can_subscribe=True,
                    can_publish_data=False,
                )
            )
            .to_jwt()
        )

    @property
    def items(self) -> dict[str, WorldItem]:
        """Expose current item map owned by the item service."""

        return self.item_service.items

    def _persist_client_position(
        self, client: ClientConnection, *, force: bool = False
    ) -> None:
        """Persist one authenticated client's last known position with debounce."""

        if not client.user_id:
            return
        now_ms = self.item_service.now_ms()
        if not force:
            last_saved_ms = self._last_position_persist_ms_by_user.get(
                client.user_id, 0
            )
            if now_ms - last_saved_ms < POSITION_PERSIST_DEBOUNCE_MS:
                return
        position = (
            self.elevator_runtime.recovery_position(client)
            or self.item_runtime.recovery_position(client)
            or self.incline_service.recovery_landing(client)
            or (client.x, client.y, client.z)
        )
        self.auth_service.set_last_position(
            client.user_id, *position, client.facing_deg
        )
        self._last_position_persist_ms_by_user[client.user_id] = now_ms

    def _persist_client_last_seen(
        self, client: ClientConnection, *, force: bool = False
    ) -> None:
        """Persist one authenticated client's grid presence with debounce."""

        if not client.user_id:
            return
        now_ms = self.item_service.now_ms()
        client.last_seen_at_ms = now_ms
        if not force:
            last_saved_ms = self._last_seen_persist_ms_by_user.get(client.user_id, 0)
            if now_ms - last_saved_ms < LAST_SEEN_PERSIST_DEBOUNCE_MS:
                return
        self.auth_service.touch_last_seen(client.user_id, now_ms)
        self._last_seen_persist_ms_by_user[client.user_id] = now_ms

    def _auth_policy(self) -> dict[str, int]:
        """Return server-auth policy limits advertised to clients."""

        return {
            "usernameMinLength": self.auth_service.username_min_length,
            "usernameMaxLength": self.auth_service.username_max_length,
            "passwordMinLength": self.auth_service.password_min_length,
            "passwordMaxLength": self.auth_service.password_max_length,
        }

    @staticmethod
    def _normalize_base_path(value: str) -> str:
        """Normalize one instance base path to leading/trailing slash form."""

        text = str(value).strip()
        if not text or text == "/":
            return "/"
        return f"/{text.strip('/')}/"

    def _base_path_join(self, suffix: str) -> str:
        """Join one instance-relative route suffix to the configured base path."""

        token = suffix.lstrip("/")
        if self.base_path == "/":
            return f"/{token}"
        return f"{self.base_path}{token}"

    @staticmethod
    def _session_cookie_name_for_base_path(base_path: str) -> str:
        """Return one deterministic session cookie name for the configured instance path."""

        if base_path == "/":
            return AUTH_SESSION_COOKIE_NAME
        suffix = re.sub(r"[^a-z0-9]+", "_", base_path.strip("/").casefold()).strip("_")
        if not suffix:
            return AUTH_SESSION_COOKIE_NAME
        return f"chgrid_session_{suffix}"

    def _session_cookie_secure(self, request: HttpRequest | None = None) -> bool:
        """Return True when session cookies should be marked Secure."""

        if self._ssl_context is not None:
            return True
        if request is None:
            return False
        forwarded = (
            str(request.headers.get("X-Forwarded-Proto", ""))
            .split(",", 1)[0]
            .strip()
            .lower()
        )
        return forwarded == "https"

    def _session_cookie_header(
        self, token: str, *, request: HttpRequest | None = None
    ) -> str:
        """Build Set-Cookie header value for a valid session token."""

        secure = "; Secure" if self._session_cookie_secure(request) else ""
        return (
            f"{self.auth_session_cookie_name}={token}; Path={self.base_path}; HttpOnly; SameSite=Lax; "
            f"Max-Age={AUTH_SESSION_COOKIE_MAX_AGE_SECONDS}{secure}"
        )

    def _clear_session_cookie_header(
        self, *, request: HttpRequest | None = None
    ) -> str:
        """Build Set-Cookie header value that expires the session cookie."""

        secure = "; Secure" if self._session_cookie_secure(request) else ""
        return f"{self.auth_session_cookie_name}=; Path={self.base_path}; HttpOnly; SameSite=Lax; Max-Age=0{secure}"

    def _origin_allowed(self, request: HttpRequest) -> bool:
        """Return whether one auth helper HTTP request comes from the configured app origin."""

        if not self.host_origin:
            return False
        raw_origin = str(request.headers.get("Origin", "")).strip()
        if raw_origin:
            try:
                origin = normalize_origin(raw_origin)
            except ValueError:
                return False
            return origin == self.host_origin

        fetch_site = str(request.headers.get("Sec-Fetch-Site", "")).strip().lower()
        if fetch_site == "same-origin":
            return True

        raw_referer = str(request.headers.get("Referer", "")).strip()
        if not raw_referer:
            return False
        try:
            parts = urlsplit(raw_referer)
            referer_origin = urlunsplit((parts.scheme, parts.netloc, "", "", ""))
            return (
                normalize_origin(referer_origin, field_name="referer")
                == self.host_origin
            )
        except ValueError:
            return False

    @staticmethod
    def _cookie_value(cookie_header: str, name: str) -> str:
        """Extract one cookie value by name from a Cookie header."""

        for segment in cookie_header.split(";"):
            key, separator, raw_value = segment.strip().partition("=")
            if separator and key == name:
                return raw_value.strip()
        return ""

    async def _process_http_request(
        self, _connection: object, request: HttpRequest
    ) -> HttpResponse | None:
        """Serve public login branding and same-origin session cookie helpers."""

        path = request.path.split("?", 1)[0]
        sound_prefix = self._base_path_join("auth/session/sounds/")
        if path.startswith(sound_prefix):
            identifier = path[len(sound_prefix) :]
            return await asyncio.to_thread(
                sound_library_actions.serve_asset,
                self.sound_library,
                request,
                identifier,
            )
        if path == self._base_path_join("auth/session/branding"):
            branding = self._grid_branding().model_dump_json(exclude={"type"})
            headers = Headers()
            headers["Content-Type"] = "application/json; charset=utf-8"
            headers["Cache-Control"] = "no-store"
            return HttpResponse(200, "OK", headers, branding.encode("utf-8"))
        auth_paths = {
            self.auth_session_cookie_set_path,
            self.auth_session_cookie_clear_path,
            self.auth_session_cookie_check_path,
        }
        if path == self.websocket_path:
            return None
        if path not in auth_paths:
            headers = Headers()
            headers["Content-Type"] = "text/plain; charset=utf-8"
            headers["Cache-Control"] = "no-store"
            return HttpResponse(404, "Not Found", headers, b"not found")

        headers = Headers()
        headers["Content-Type"] = "text/plain; charset=utf-8"
        headers["Cache-Control"] = "no-store"
        client_header = str(
            request.headers.get(AUTH_SESSION_COOKIE_CLIENT_HEADER, "")
        ).strip()
        if client_header != "1":
            return HttpResponse(400, "Bad Request", headers, b"missing client header")
        if not self._origin_allowed(request):
            return HttpResponse(403, "Forbidden", headers, b"origin not allowed")

        if path == self.auth_session_cookie_check_path:
            cookie_header = str(request.headers.get("Cookie", "")).strip()
            token = self._cookie_value(cookie_header, self.auth_session_cookie_name)
            if not token:
                return HttpResponse(401, "Unauthorized", headers, b"missing session")
            try:
                self.auth_service.resume(token)
            except AuthError:
                return HttpResponse(401, "Unauthorized", headers, b"invalid session")
            return HttpResponse(204, "No Content", headers, b"")

        if path == self.auth_session_cookie_clear_path:
            authorization = str(request.headers.get("Authorization", "")).strip()
            clear_cookie = True
            if authorization.lower().startswith("bearer "):
                cookie_header = str(request.headers.get("Cookie", "")).strip()
                cookie_token = self._cookie_value(
                    cookie_header, self.auth_session_cookie_name
                )
                clear_cookie = self.auth_service.revoke_reconnect(
                    authorization[7:].strip(), cookie_token=cookie_token
                )
            if clear_cookie:
                headers["Set-Cookie"] = self._clear_session_cookie_header(
                    request=request
                )
            return HttpResponse(200, "OK", headers, b"cleared")

        authorization = str(request.headers.get("Authorization", "")).strip()
        if not authorization.lower().startswith("bearer "):
            return HttpResponse(400, "Bad Request", headers, b"missing bearer token")
        token = authorization[7:].strip()
        if not token:
            return HttpResponse(400, "Bad Request", headers, b"missing bearer token")
        try:
            session = self.auth_service.resume(token)
        except AuthError:
            return HttpResponse(401, "Unauthorized", headers, b"invalid session")
        headers["Set-Cookie"] = self._session_cookie_header(
            session.token, request=request
        )
        return HttpResponse(200, "OK", headers, b"ok")

    def _session_token_from_websocket_cookie(self, websocket: object) -> str:
        """Read session token from websocket handshake Cookie header."""

        request = getattr(websocket, "request", None)
        headers = getattr(request, "headers", None)
        if headers is None:
            return ""
        cookie_header = str(headers.get("Cookie", "")).strip()
        if not cookie_header:
            return ""
        return self._cookie_value(cookie_header, self.auth_session_cookie_name)

    def _build_admin_menu_actions_for_client(
        self, client: ClientConnection | None
    ) -> list:
        """Build server-authored admin menu actions allowed for one client."""

        if client is None:
            return []
        return admin_menu_actions(client.permissions or set())

    @staticmethod
    def _sorted_permissions(values: set[str] | tuple[str, ...] | None) -> list[str]:
        """Return deterministic sorted permission list."""

        if not values:
            return []
        return sorted(str(value) for value in values if str(value).strip())

    def _client_has_permission(self, client: ClientConnection, key: str) -> bool:
        """Return whether one authenticated client currently has a permission key."""

        if client.revoked or not client.authenticated or not client.user_id:
            return False
        if client.permissions is None:
            client.permissions = self.auth_service.get_user_permissions(client.user_id)
        return key in client.permissions

    def _refresh_client_permissions(self, client: ClientConnection) -> list[str]:
        """Refresh one client's role/permissions from auth storage and return permissions list."""

        if not client.user_id:
            client.permissions = set()
            return []
        user = self.auth_service.get_user_by_id(client.user_id)
        if user is None or user.status != "active":
            client.permissions = set()
            return []
        client.role = user.role
        client.permissions = set(user.permissions)
        return self._sorted_permissions(client.permissions)

    async def _send_auth_permissions(self, client: ClientConnection) -> None:
        """Push one authenticated client's current role + permission set."""

        permissions = self._refresh_client_permissions(client)
        self._sync_media_permission(client)
        await self.delivery.send(
            client,
            AuthPermissionsPacket(
                type="auth_permissions",
                role=client.role,
                voiceSendAllowed=self._client_has_permission(client, "voice.send"),
                commandAccess=command_palette.command_access(self, client),
                itemTemplateImport=self.item_runtime.templates.import_offer(client),
                builderMenu=builder_menu(set(permissions)),
                checkpointUi=checkpoint_ui(set(permissions)),
                adminMenuActions=self._build_admin_menu_actions_for_client(client),
            ),
        )
        if not self._client_has_permission(client, "voice.send"):
            await self.channel_routing.set_speaking(client, False)
        await self.item_runtime.refresh_controls(client)
        # A publisher's role change alters every listener's permitted source set.
        event = object()
        for listener in list(self.clients.values()):
            projected = self.voice_acoustics.project(listener, event)
            if projected is not None:
                await self.delivery.send(listener, projected)

    def _sync_media_permission(self, client: ClientConnection) -> None:
        """Track media grants separately from signaling permission cache refreshes."""
        allowed = self._client_has_permission(client, "voice.send")
        if (
            client.media_publish_allowed is not None
            and client.media_publish_allowed != allowed
        ):
            self.media_authorization.change(
                client.id, allowed, client.media_token_expires_at
            )
        if client.media_token_expires_at:
            client.media_publish_allowed = allowed

    def _connections_for_user(self, user_id: str) -> list[ClientConnection]:
        """Return every authenticated connection for one user, joined or not."""

        return [
            connection
            for connection in self.authenticated_clients.values()
            if connection.user_id == user_id
        ]

    async def _close_with_auth_failure(
        self, client: ClientConnection, message: str
    ) -> None:
        """Tell one connection its account is no longer usable, then close it."""

        await self.delivery.send(
            client, AuthResultPacket(type="auth_result", ok=False, message=message)
        )
        await client.websocket.close()

    async def _revoke_user_connections(self, user_id: str, message: str) -> None:
        """Revoke every connection for one user, then notify and close each one."""

        connections = self._connections_for_user(user_id)
        for connection in connections:
            connection.revoked = True
            self.media_authorization.change(
                connection.id, None, connection.media_token_expires_at
            )
        results = await asyncio.gather(
            *(
                self._close_with_auth_failure(connection, message)
                for connection in connections
            ),
            return_exceptions=True,
        )
        for connection, result in zip(connections, results):
            if isinstance(result, Exception):
                LOGGER.warning(
                    "revoked connection close failed id=%s: %s", connection.id, result
                )

    async def _sync_permissions_for_user_ids(self, user_ids: list[str]) -> None:
        """Refresh and push permissions for authenticated clients matching user ids."""

        wanted = {str(user_id) for user_id in user_ids}
        if not wanted:
            return
        for active in list(self.authenticated_clients.values()):
            if not active.user_id or active.user_id not in wanted:
                continue
            await self._send_auth_permissions(active)

    def _flush_state_save(self) -> None:
        """Immediately flush pending item/structure state and clear debounce state."""

        if self._pending_state_save_handle is not None:
            self._pending_state_save_handle.cancel()
            self._pending_state_save_handle = None
        self._pending_state_save_started_at = None
        self.world_store.save()

    def _request_state_save(self) -> None:
        """Debounce/coalesce world-state persistence to reduce write churn."""

        loop = asyncio.get_running_loop()
        now = loop.time()
        if self._pending_state_save_started_at is None:
            self._pending_state_save_started_at = now
        elapsed_ms = int((now - self._pending_state_save_started_at) * 1000)
        if elapsed_ms >= self.state_save_max_delay_ms:
            self._flush_state_save()
            return
        if self._pending_state_save_handle is not None:
            self._pending_state_save_handle.cancel()
        remaining_ms = max(0, self.state_save_max_delay_ms - elapsed_ms)
        delay_ms = min(self.state_save_debounce_ms, remaining_ms)
        self._pending_state_save_handle = loop.call_later(
            delay_ms / 1000, self._flush_state_save
        )

    @staticmethod
    def _peer_ip(client: ClientConnection) -> str | None:
        """Return the normalized socket peer before considering forwarding headers."""
        address = getattr(client.websocket, "remote_address", None)
        if isinstance(address, tuple) and address:
            address = address[0]
        return SignalingServer._normalized_ip(address)

    @staticmethod
    def _client_ip(client: ClientConnection) -> str:
        """Return the client address used for audit logs and authentication limits."""
        peer_ip = SignalingServer._peer_ip(client)
        if peer_ip is None:
            return "unknown"
        if not (client.trusted_proxy or ipaddress.ip_address(peer_ip).is_loopback):
            return peer_ip

        request = getattr(client.websocket, "request", None)
        headers = getattr(request, "headers", None)
        if headers is None:
            return peer_ip
        try:
            forwarded = str(headers.get("X-Forwarded-For", "")).strip()
        except MultipleValuesError:
            return peer_ip
        if not forwarded:
            return peer_ip
        # Only the nearest forwarded address was supplied by the trusted hop.
        # A malformed final address must not expose an earlier client-supplied value.
        return SignalingServer._normalized_ip(forwarded.rsplit(",", 1)[-1]) or peer_ip

    async def _identify_proxy(self, client: ClientConnection) -> None:
        """Trust a connection only when its peer matches the configured proxy host."""
        if not self.trusted_proxy_host:
            return
        peer_ip = self._peer_ip(client)
        if peer_ip is None or ipaddress.ip_address(peer_ip).is_loopback:
            return
        try:
            async with asyncio.timeout(3):
                addresses = await asyncio.get_running_loop().getaddrinfo(
                    self.trusted_proxy_host, None, type=socket.SOCK_STREAM
                )
        except OSError:
            LOGGER.warning(
                "Could not resolve trusted proxy host %s", self.trusted_proxy_host
            )
            return
        client.trusted_proxy = any(
            self._normalized_ip(info[4][0]) == peer_ip for info in addresses
        )

    @staticmethod
    def _normalized_ip(value: object) -> str | None:
        """Return normalized IP text or None when input is invalid."""

        if value is None:
            return None
        text = str(value).strip()
        if not text:
            return None
        if text.startswith("[") and text.endswith("]"):
            text = text[1:-1]
        try:
            address = ipaddress.ip_address(text)
            if isinstance(address, ipaddress.IPv6Address) and address.ipv4_mapped:
                return str(address.ipv4_mapped)
            return str(address).split("%", 1)[0]
        except ValueError:
            return None

    def _is_in_bounds(self, x: int, y: int) -> bool:
        """Check whether a coordinate is inside server-authoritative world bounds."""

        return any(
            platform.startX <= x <= platform.endX
            and platform.startY <= y <= platform.endY
            for platform in self.platform_service.platforms.values()
        )

    def item_choices(self, client: ClientConnection) -> list[dict[str, str]]:
        """Items a person can choose in an editor: held first, then the item list."""
        return item_choices(self, client)

    def _floor_name(self, x: int, y: int, z: int) -> str:
        """Name the standing surface at an item's specific landing."""
        platform = self.platform_service.platform_at(x, y, z)
        return platform.name if platform else f"open air at z {z}"

    def _consume_rate_limit(
        self, client: ClientConnection, name: RateLimitName
    ) -> bool:
        """Count one action against a per-client fixed window; return whether it is allowed."""

        limit, window_ms = self.rate_limits[name]
        window_index = self.item_service.now_ms() // window_ms
        used_window, used = client.rate_limit_windows.get(name, (window_index, 0))
        if used_window != window_index:
            used = 0
        if used >= limit:
            return False
        client.rate_limit_windows[name] = (window_index, used + 1)
        return True

    async def start(self) -> None:
        """Start websocket serving and run until cancelled."""

        protocol = "wss" if self._ssl_context else "ws"
        LOGGER.info(
            "starting signaling server on %s://%s:%d", protocol, self.host, self.port
        )
        try:
            await self.item_runtime.start()
            self.door_runtime.start()
            self.travelator_runtime.start()
            self.media_authorization.start()
            async with serve(
                self._handle_client,
                self.host,
                self.port,
                ssl=self._ssl_context,
                max_size=self.max_message_size,
                origins=[Origin(self.host_origin)] if self.host_origin else None,
                process_request=self._process_http_request,
            ):
                await asyncio.Future()
        finally:
            cause = sys.exception()
            try:
                await stop_server(self)
            except BaseException:
                if cause is None:
                    raise
                LOGGER.exception(
                    "server teardown interrupted while preserving original stop cause"
                )

    async def _handle_client(self, websocket: ServerConnection) -> None:
        """Handle one websocket client's connect/message/disconnect lifecycle."""

        client = ClientConnection(websocket=websocket, id=str(uuid.uuid4()))
        LOGGER.info("websocket opened id=%s", client.id)

        try:
            request = getattr(websocket, "request", None)
            request_path = str(getattr(request, "path", "")).split("?", 1)[0]
            if request_path != self.websocket_path:
                await websocket.close()
                return
            await self._identify_proxy(client)
            explicit_credentials = "credentials" in parse_qs(
                urlsplit(str(getattr(request, "path", ""))).query
            ).get("auth", [])
            cookie_token = (
                ""
                if explicit_credentials
                else self._session_token_from_websocket_cookie(websocket)
            )
            if cookie_token:
                await self.admission.handle_auth(
                    client,
                    AuthResumePacket(type="auth_resume", sessionToken=cookie_token),
                    cookie_handshake=True,
                )
            if not client.authenticated:
                await self.admission.send_auth_required(client)
            async for raw_message in websocket:
                if isinstance(raw_message, bytes):
                    raw_message = raw_message.decode("utf-8", errors="replace")
                await self._handle_message(client, raw_message)
        except Exception:
            LOGGER.exception(
                "client message loop error id=%s ip=%s",
                client.id,
                self._client_ip(client),
            )
        finally:
            client.revoked = True
            async with self._world_gate.operation():
                await self._disconnect_client(client)

    async def _disconnect_client(self, client: ClientConnection) -> None:
        """Retire presence/runtime state exactly once while holding the world gate."""

        if client.climb_task is not None:
            client.climb_task.cancel()
        self.sound_library.abort_uploads(client.id)
        self.media_authorization.change(client.id, None, client.media_token_expires_at)
        self._door_action_snapshots.pop(client.id, None)
        if self.authenticated_clients.get(client.websocket) is client:
            self.authenticated_clients.pop(client.websocket, None)
        websocket = client.websocket
        client.authenticated = False
        client.permissions = set()
        if websocket in self.clients:
            disconnected = self.clients.pop(websocket)
            # Like an elevator rider, leave from the nearest endpoint so dropped
            # items and the saved position rest on a platform. Resolve it before
            # the first await: once off the roster, the incline may be deleted.
            landing = self.incline_service.recovery_landing(disconnected)
            if landing is not None:
                disconnected.x, disconnected.y, disconnected.z = landing
            disconnected.incline_id = None
            disconnected.incline_progress = None
            dropped: list[WorldItem] = []
            try:
                self.elevator_runtime.prepare_disconnect(disconnected)
            except Exception:
                LOGGER.exception(
                    "disconnect elevator landing failed id=%s", disconnected.id
                )
            try:
                dropped = await self.item_runtime.release_carried_items(disconnected)
            except Exception:
                LOGGER.exception(
                    "disconnect carried-item drop failed id=%s", disconnected.id
                )
            await self.runtime_events.disconnected(disconnected)
            self.transient_acoustics.release_session(disconnected)
            self.travelator_runtime.release_client(disconnected)
            # Each step is guarded so one failure cannot skip the rest or
            # stop other users from hearing that this user left.
            try:
                self.door_runtime.release_client(disconnected)
                await self.item_runtime.prepare_client_disconnect(disconnected)
            except Exception:
                LOGGER.exception(
                    "disconnect item release failed id=%s", disconnected.id
                )
            try:
                self._persist_client_position(disconnected, force=True)
            except Exception:
                LOGGER.exception(
                    "disconnect position save failed id=%s", disconnected.id
                )
            try:
                self._persist_client_last_seen(disconnected, force=True)
            except Exception:
                LOGGER.exception(
                    "disconnect last-seen save failed id=%s", disconnected.id
                )
            if disconnected.user_id:
                self._last_position_persist_ms_by_user.pop(disconnected.user_id, None)
                self._last_seen_persist_ms_by_user.pop(disconnected.user_id, None)
            try:
                await self.item_runtime.finish_client_disconnect(disconnected, dropped)
            except Exception:
                LOGGER.exception(
                    "disconnect carried-item publish failed id=%s", disconnected.id
                )
            LOGGER.info(
                "client disconnected id=%s nickname=%s total=%d",
                disconnected.id,
                disconnected.nickname,
                len(self.clients),
            )
            await self.delivery.broadcast(
                UserLeftPacket(type="user_left", id=disconnected.id),
                exclude=disconnected,
            )
            await self.delivery.broadcast(
                BroadcastChatMessagePacket(
                    type="chat_message",
                    message=f"{disconnected.nickname} has logged out.",
                    system=True,
                ),
                exclude=disconnected,
            )
        elif client.user_id:
            # Admission binds inventory before sending the first snapshot.
            # If that write fails or the account is revoked, it never joins the roster.
            try:
                if held := await self.item_runtime.release_carried_items(client):
                    await self.item_runtime.finish_client_disconnect(client, held)
            except Exception:
                LOGGER.exception("failed admission inventory cleanup id=%s", client.id)

    async def _send_welcome(self, client: ClientConnection) -> None:
        """Send a complete world snapshot and optional voice credentials."""

        await self.door_runtime.expire()
        packet = self._welcome_packet(client)
        if not await self.delivery.try_send(client, packet):
            return
        await self._send_livekit_token(client)

    def _welcome_packet(self, client: ClientConnection) -> WelcomePacket:
        """Capture a detached world snapshot without waiting on any transport."""

        users = [
            RemoteUser(
                id=other.id,
                userId=other.user_id,
                nickname=other.nickname,
                x=other.x,
                y=other.y,
                z=other.z,
                facingDeg=other.facing_deg,
                acousticZoneId=client_acoustic_zone_id(other),
                ridingTravelatorId=other.riding_travelator_id,
            )
            for ws, other in self.clients.items()
            if ws is not client.websocket
        ]
        door_actions = self.door_runtime.available_actions(client)
        elevator_actions = self.elevator_runtime.available_actions(client)
        self._door_action_snapshots[client.id] = [
            *door_actions,
            *(e.model_dump() for e in elevator_actions),
        ]
        self._reset_projected_ownership(client)
        capabilities = [
            "chat_submit",
            "command_menu",
            "command_text_request",
            "move",
            "climb",
            "teleport_to",
            "context_actions",
            "travelator_motion",
            "travelator_authoring",
            "incline_authoring",
            "elevator_authoring",
            "builder_action_ids",
            "door_interact",
            "builder_authoring",
            "item_actions",
            "sound_library",
        ]
        if self.livekit_enabled:
            capabilities.append("livekit_voice")
        return WelcomePacket(
            type="welcome",
            doorActions=door_actions,
            elevatorActions=elevator_actions,
            id=client.id,
            player=RemoteUser(
                id=client.id,
                userId=client.user_id,
                nickname=client.nickname,
                x=client.x,
                y=client.y,
                z=client.z,
                facingDeg=client.facing_deg,
                acousticZoneId=client_acoustic_zone_id(client),
                ridingTravelatorId=client.riding_travelator_id,
            ),
            users=users,
            **public_world(self),
            worldConfig={
                "gridSize": self.grid_size,
                "textPolicy": TEXT_POLICY,
                "chatDeliveryPolicy": CHAT_DELIVERY_POLICY,
                "movementTickMs": self.movement.tick_ms,
                "movementPolicy": self.movement.policy(client).model_dump(
                    exclude={"type"}
                ),
                "hearingRadius": self.hearing_radius,
                "movementMaxStepsPerTick": self.movement.max_steps_per_tick,
                "floors": [
                    platform.model_dump(include={"id", "name", "z"})
                    for platform in self.platform_service.platforms.values()
                ],
                "structurePresets": self.structure_service.preset_snapshot(),
                "ambianceTypes": self.ambiance_service.ambiance_type_snapshot(),
                "soundLibrary": self.sound_library.catalog(),
                "footstepSets": [
                    entry.model_dump() for entry in self.platform_service.footstep_sets
                ],
            },
            uiDefinitions=self._build_ui_definitions(client),
            serverInfo={
                "instanceId": self.instance_id,
                "capabilities": capabilities,
                **self.release.handshake(),
                # Cached 0.1.x pages use this key to request their first refresh.
                "expectedClientRevision": self.release.client,
                "gridName": self.grid_name,
                "welcomeMessage": self.welcome_message,
                "motd": self.motd,
            },
            auth={
                "authenticated": client.authenticated,
                "userId": client.user_id,
                "username": client.username,
                "role": client.role if client.authenticated else None,
                "voiceSendAllowed": self._client_has_permission(client, "voice.send"),
                "policy": self._auth_policy(),
            },
        )

    async def _send_livekit_token(
        self, client: ClientConnection, *, request: bool = False
    ) -> None:
        """Send fresh voice credentials only to this authenticated browser."""

        if not client.authenticated or client.revoked:
            return
        if not self.livekit_enabled:
            if request and client.world_ready:
                await self.delivery.send(client, LiveKitUnavailablePacket())
            return
        token = self._generate_livekit_token(client)
        client.media_token_expires_at = time.monotonic() + TOKEN_TTL_SECONDS
        self._sync_media_permission(client)
        await self.delivery.send(
            client,
            LiveKitTokenPacket(type="livekit_token", token=token, url=self.livekit_url),
        )

    def _grid_branding(self) -> GridBrandingPacket:
        return GridBrandingPacket(
            gridName=self.grid_name, welcomeMessage=self.welcome_message
        )

    async def _publish_grid_branding(self) -> None:
        """Update the title of active sessions after a saved branding edit."""
        await self.delivery.broadcast(self._grid_branding())

    def _build_ui_definitions(self, client: ClientConnection | None = None) -> dict:
        """Build server-owned UI definitions for item/menu rendering."""

        item_types: list[dict] = []
        for item_type in ITEM_TYPE_SEQUENCE:
            editable = list(ITEM_TYPE_EDITABLE_PROPERTIES.get(item_type, ("title",)))
            item_types.append(
                {
                    "type": item_type,
                    "label": ITEM_TYPE_LABELS.get(item_type, item_type),
                    "tooltip": ITEM_TYPE_TOOLTIPS.get(item_type),
                    "capabilities": list(get_item_definition(item_type).capabilities),
                    "editableProperties": editable,
                    "propertyMetadata": ITEM_TYPE_PROPERTY_METADATA.get(item_type, {}),
                    "interactionMetadata": get_item_interaction_metadata(item_type),
                    "globalProperties": get_item_global_properties(item_type),
                }
            )
        template_import = self.item_runtime.templates.import_offer(client)
        return {
            "builderCatalog": {
                **builder_catalog(
                    self.platform_service.footstep_sets,
                    wall_presets=self.structure_service.preset_snapshot(),
                    ambiance_types=self.ambiance_service.ambiance_type_snapshot(),
                ),
                "root": builder_menu(
                    (client.permissions or set()) if client else set()
                ),
            },
            "itemTypeOrder": list(ITEM_TYPE_SEQUENCE),
            "itemTypes": item_types,
            "itemPresets": preset_offers(),
            **({"itemTemplateImport": template_import} if template_import else {}),
            "facingLabels": FACING_LABELS,
            "commandMetadata": {"mainModeActions": command_palette.COMMANDS},
            "commandAccess": command_palette.command_access(self, client)
            if client
            else {},
            "checkpointUi": checkpoint_ui(
                (client.permissions or set()) if client else set()
            ),
            "itemManagement": {"actions": list(ITEM_MANAGEMENT_ACTION_DEFINITIONS)},
            "adminMenu": {"actions": self._build_admin_menu_actions_for_client(client)},
        }

    def _can_manage_checkpoint(self, client: ClientConnection, action: str) -> bool:
        """Check both operation authority and required preview visibility."""

        permission = {
            "capture": "world.checkpoint.capture",
            "list": "world.checkpoint.view",
            "preview": "world.checkpoint.view",
            "restore": "world.checkpoint.restore",
        }[action]
        return self._client_has_permission(client, permission) and (
            action != "restore"
            or self._client_has_permission(client, "world.checkpoint.view")
        )

    async def _handle_checkpoint_packet(
        self, client: ClientConnection, packet: CheckpointActionPacket
    ) -> None:
        """Perform one authorized checkpoint operation under the world mutation gate."""

        action = packet.operation
        data = packet.intent.data
        checkpoint_id = data.get("checkpointId")
        world_revision = data.get("worldRevision")

        result = CheckpointResultPacket(
            type="checkpoint_result",
            requestId=packet.requestId,
            action=action or "list",
            ok=False,
            message="Not authorized to manage world checkpoints.",
            checkpointUi=checkpoint_ui(client.permissions or set()),
        )
        if action is None or not self._can_manage_checkpoint(client, action):
            await self.delivery.send(client, result)
            return
        creator = client.username or client.nickname
        try:
            if action == "capture":
                captured = self.world_store.capture(
                    (packet.value or "").strip(), creator
                )
                result.checkpoints = [
                    project_summary(CheckpointSummary.model_validate(captured))
                ]
                result.message = "Checkpoint saved."
            elif action == "list":
                try:
                    page_index = max(0, int(data.get("page", "0")))
                except ValueError as exc:
                    raise CheckpointError(
                        "Choose an available checkpoint page."
                    ) from exc
                page = self.world_store.list_checkpoints(page_index)
                result.checkpoints = [
                    project_summary(CheckpointSummary.model_validate(entry))
                    for entry in page["checkpoints"]
                ]
                result.page = page_index
                result.hasNext = (result.page + 1) * PAGE_SIZE < page["total"]
                result.message = "World checkpoints."
            elif action == "preview":
                if checkpoint_id is None:
                    raise CheckpointError("Choose a checkpoint to preview.")
                result.preview = project_preview(
                    CheckpointPreview.model_validate(
                        self.world_store.preview(checkpoint_id)
                    ),
                    "world.checkpoint.restore" in (client.permissions or set()),
                )
                result.message = "Checkpoint preview ready."
            else:
                if checkpoint_id is None or world_revision is None:
                    raise CheckpointError(
                        "Preview this checkpoint before restoring it."
                    )
                current_preview = project_preview(
                    CheckpointPreview.model_validate(
                        self.world_store.preview(checkpoint_id)
                    ),
                    "world.checkpoint.restore" in (client.permissions or set()),
                )
                if current_preview.worldRevision != world_revision:
                    result.preview = current_preview
                    raise CheckpointError("World changed. Review and retry.")
                landings = incline_landings(self)
                restored = self.world_store.restore(
                    checkpoint_id,
                    world_revision,
                    creator,
                )
                if self._pending_state_save_handle is not None:
                    self._pending_state_save_handle.cancel()
                    self._pending_state_save_handle = None
                self._pending_state_save_started_at = None
                await reconcile_world_restore(self, landings)
                summary = project_summary(
                    CheckpointSummary.model_validate(restored["checkpoint"])
                )
                result.checkpoints = [summary]
                result.message = f"Restored checkpoint {summary.label or summary.id}."
                if not restored["durable"]:
                    result.message += " The live world was restored, but saving the selection to disk could not be confirmed."
                await self.delivery.broadcast(
                    BroadcastChatMessagePacket(
                        type="chat_message",
                        message=result.message,
                        system=True,
                    ),
                    exclude=client,
                )
                LOGGER.info(
                    "world restored actor=%s checkpoint=%s", client.user_id, summary.id
                )
            result.ok = True
            if action == "list" and result.page is not None:
                result.checkpointUi = checkpoint_ui(
                    client.permissions or set(), result.page, result.hasNext
                )
        except CheckpointError as exc:
            result.message = str(exc)
        except OSError:
            LOGGER.exception(
                "checkpoint operation failed action=%s actor=%s",
                action,
                client.user_id,
            )
            result.message = "Checkpoint storage failed. Please check the server log."
        await self.delivery.send(client, result)

    async def _handle_message(self, client: ClientConnection, raw_message: str) -> None:
        """Decode, validate, and route one inbound client packet."""

        if client.revoked or client.session_replaced:
            return
        try:
            payload = json.loads(raw_message)
        except json.JSONDecodeError:
            PACKET_LOGGER.warning("non-json packet from id=%s", client.id)
            return

        custom = self.item_runtime.packet_schemas.find(
            payload.get("type") if isinstance(payload, dict) else None
        )
        if custom is not None:
            correlation = payload.get("requestId")
            correlation = (
                correlation
                if isinstance(correlation, str) and 1 <= len(correlation) <= 128
                else None
            )
            try:
                custom_packet = custom.model.model_validate(payload)
            except ValidationError as exc:
                PACKET_LOGGER.warning(
                    "invalid registered packet from id=%s: %s", client.id, exc
                )
                await self.item_runtime.send_result(
                    client,
                    False,
                    "use",
                    "Submit a valid item action.",
                    request_id=correlation,
                )
                return
            if not client.authenticated:
                await self.delivery.send(
                    client,
                    AuthResultPacket(
                        type="auth_result",
                        ok=False,
                        message="Authenticate before sending gameplay actions.",
                    ),
                )
                return
            if not client.world_ready:
                return
            async with self._world_gate.operation(exclusive=False):
                if (
                    client.revoked
                    or client.session_replaced
                    or not client.authenticated
                    or not client.world_ready
                ):
                    return
                if not self._client_has_permission(client, custom.permission):
                    await self.item_runtime.send_result(
                        client,
                        False,
                        "use",
                        "Not authorized to use this action.",
                        request_id=correlation,
                    )
                elif not self._consume_rate_limit(client, custom.rate_limit):
                    await self.item_runtime.send_result(
                        client,
                        False,
                        "use",
                        "You are using this action too quickly.",
                        request_id=correlation,
                    )
                else:
                    await custom.handler(client, custom_packet)
            return

        try:
            packet = CLIENT_PACKET_ADAPTER.validate_python(payload)
        except ValidationError as exc:
            private_payload = isinstance(payload, dict) and (
                payload.get("type") == "private_message"
                or (
                    payload.get("type") == "chat_message"
                    and isinstance(payload.get("message"), str)
                    and is_private_command(payload["message"])
                )
            )
            if isinstance(payload, dict) and payload.get("type") == "chat_submit":
                PACKET_LOGGER.warning("invalid chat submission from id=%s", client.id)
                request_id = payload.get("requestId")
                if isinstance(request_id, str) and 1 <= len(request_id) <= 128:
                    await self.delivery.send(
                        client,
                        ChatSubmitResultPacket(
                            requestId=request_id,
                            ok=False,
                            message="Message submission is invalid.",
                        ),
                    )
            elif private_payload:
                # Never log the body: the generic error below would quote it.
                PACKET_LOGGER.warning("invalid private message from id=%s", client.id)
                await self.delivery.send(
                    client,
                    BroadcastChatMessagePacket(
                        type="chat_message",
                        message="A private message needs a recipient and 1 to 500 characters of text.",
                        system=True,
                    ),
                )
            elif isinstance(payload, dict) and payload.get("type") == "item_template":
                PACKET_LOGGER.warning(
                    "invalid item template request from id=%s", client.id
                )
                if refusal := invalid_template_result(payload):
                    await self.delivery.send(client, refusal)
            elif isinstance(payload, dict) and payload.get("type") == "item_update":
                PACKET_LOGGER.warning("invalid item field intent from id=%s", client.id)
                request_id = payload.get("requestId")
                await self.item_runtime.send_result(
                    client,
                    False,
                    "update",
                    "Submit one valid item field edit.",
                    payload.get("itemId")
                    if isinstance(payload.get("itemId"), str)
                    else None,
                    request_id=request_id
                    if isinstance(request_id, str) and len(request_id) <= 128
                    else None,
                )
            elif (
                isinstance(payload, dict) and payload.get("type") == "builder_authoring"
            ):
                PACKET_LOGGER.warning("invalid builder packet from id=%s", client.id)
                request_id = payload.get("requestId")
                kind = payload.get("kind")
                action = payload.get("action")
                if (
                    isinstance(request_id, str)
                    and 1 <= len(request_id) <= 128
                    and isinstance(kind, str)
                    and kind in {"wall", "door", "ambiance"}
                    and isinstance(action, str)
                    and action in {"inspect", "set", "create"}
                ):
                    await self.delivery.send(
                        client,
                        BuilderAuthoringResultPacket(
                            requestId=request_id,
                            kind=cast(Literal["wall", "door", "ambiance"], kind),
                            action=cast(Literal["inspect", "set", "create"], action),
                            ok=False,
                            message="Builder action is invalid.",
                        ),
                    )
            elif isinstance(payload, dict) and payload.get("type") == "grid_settings":
                PACKET_LOGGER.warning(
                    "invalid grid settings packet from id=%s", client.id
                )
                request_id = payload.get("requestId")
                action = payload.get("action")
                if (
                    isinstance(request_id, str)
                    and 1 <= len(request_id) <= 128
                    and isinstance(action, str)
                    and action in {"inspect", "set"}
                ):
                    await self.delivery.send(
                        client,
                        GridSettingsResultPacket(
                            requestId=request_id,
                            action=cast(Literal["inspect", "set"], action),
                            ok=False,
                            message="Grid settings action is invalid.",
                        ),
                    )
            elif isinstance(payload, dict) and payload.get("type") == "door_action":
                PACKET_LOGGER.warning("invalid door packet from id=%s", client.id)
            else:
                PACKET_LOGGER.warning("invalid packet from id=%s: %s", client.id, exc)
            return

        if await self.admission.handle_auth(client, packet):
            return
        if not client.authenticated:
            await self.delivery.send(
                client,
                AuthResultPacket(
                    type="auth_result",
                    ok=False,
                    message="Authenticate before sending gameplay actions.",
                ),
            )
            return

        if isinstance(packet, WelcomeReadyPacket):
            await self.admission.enter_world(client)
            return

        if isinstance(packet, VoiceSpeakingPacket):
            # A mute must still release an interruption after a burst of reports.
            if client.world_ready and (
                not packet.speaking or self._consume_rate_limit(client, "speaking")
            ):
                async with self._world_gate.operation():
                    await self.channel_routing.set_speaking(client, packet.speaking)
            return

        if isinstance(packet, WorldSoundInterestPacket):
            async with self._world_gate.operation():
                await self.transient_acoustics.handle(client, packet)
            return

        if isinstance(packet, PingPacket):
            if client.world_ready:
                self._persist_client_last_seen(client)
            await self.delivery.send(
                client,
                PongPacket(type="pong", clientSentAt=packet.clientSentAt),
            )
            return

        if not client.world_ready:
            PACKET_LOGGER.info(
                "ignoring pre-ready packet id=%s type=%s", client.id, packet.type
            )
            return

        if isinstance(packet, EffectEditorPacket) and packet.target == "voice":
            await effect_editor.handle(self, client, packet)
            return

        checkpoint = isinstance(
            packet,
            (
                CheckpointActionPacket,
                PlatformAddPacket,
                PlatformUpdatePacket,
                PlatformDeletePacket,
            ),
        )
        if isinstance(packet, CheckpointActionPacket):
            action = packet.operation
            rejection = None
            if action is None or not self._can_manage_checkpoint(client, action):
                rejection = "Not authorized to manage world checkpoints."
            elif not self._consume_rate_limit(client, "item_changes"):
                rejection = "You are requesting checkpoints too quickly. Please wait."
            if rejection is not None:
                await self.delivery.send(
                    client,
                    CheckpointResultPacket(
                        type="checkpoint_result",
                        requestId=packet.requestId,
                        action=action or "list",
                        ok=False,
                        message=rejection,
                        checkpointUi=checkpoint_ui(client.permissions or set()),
                    ),
                )
                return
        async with self._world_gate.operation(exclusive=checkpoint):
            if checkpoint:
                # Keep the exclusive gate until a published restore has finished
                # reconciling every client, even if the requesting connection leaves.
                operation = asyncio.create_task(
                    self._handle_world_packet(client, packet)
                )
                interrupted = False
                while not operation.done():
                    try:
                        await asyncio.shield(operation)
                    except asyncio.CancelledError:
                        interrupted = True
                operation.result()
                if interrupted:
                    raise asyncio.CancelledError
            else:
                await self._handle_world_packet(client, packet)

    @property
    def grid_name(self) -> str:
        """Read the title from its authoritative settings owner."""
        return self.grid_settings.grid_name

    @property
    def welcome_message(self) -> str:
        """Read the description from its authoritative settings owner."""
        return self.grid_settings.welcome_message

    @property
    def motd(self) -> str:
        """Read the current message without a second mutable settings copy."""
        return self.grid_settings.motd

    def _apply_grid_settings(self) -> None:
        """Apply accepted settings to services with their own derived projections."""
        self.world_store.source_grid = self.grid_name
        self.platform_service.set_start_square(self.grid_settings.start_square)

    async def _handle_world_packet(
        self, client: ClientConnection, packet: ClientPacket
    ) -> None:
        """Serialize gameplay mutations with checkpoint publication and restore."""

        if (
            client.revoked
            or client.session_replaced
            or not client.authenticated
            or not client.world_ready
        ):
            return

        if await self._world_handlers.handle(client, packet):
            return

        if isinstance(packet, EffectEditorPacket):
            await effect_editor.handle(self, client, packet)
            return

        if isinstance(packet, WorldReadoutPacket):
            await self.delivery.send(client, readout(self, client, packet))
            return

        if isinstance(packet, LocatePacket):
            located = locate(
                client,
                packet.kind,
                self.clients.values(),
                self.items.values(),
            )
            if located.target is not None:
                target = located.target
                if packet.kind == "user" and (peer := self._find_by_id(target.id)):
                    target.position = fractional_position(
                        peer, acoustic_point(peer, self.incline_service)
                    )
                target.description = readout_entry(
                    self, client, packet.kind, target.id, target.x, target.y, target.z
                ).description
            await self.delivery.send(client, located)
            return

        if isinstance(packet, SoundLibraryRequest):
            await sound_library_actions.handle(self, client, packet)
            return

        if isinstance(packet, CommandTextRequestPacket):
            await self.delivery.send(
                client, command_palette.text_prompt(self, client, packet)
            )
            return

        if isinstance(packet, CommandMenuRequestPacket):
            await self.delivery.send(
                client, command_palette.project(self, client, packet)
            )
            return

        if isinstance(packet, CheckpointActionPacket):
            await self._handle_checkpoint_packet(client, packet)
            return

        if isinstance(packet, LiveKitTokenRequestPacket):
            if client.world_ready:
                await self._send_livekit_token(client, request=True)
            return

        if isinstance(packet, TeleportToPacket):
            await self.teleport_targets.handle(client, packet)
            return

        if isinstance(
            packet, (ItemAddPacket, ItemDuplicatePacket)
        ) and not self._consume_rate_limit(client, "item_changes"):
            await self.item_runtime.send_result(
                client,
                False,
                "duplicate" if isinstance(packet, ItemDuplicatePacket) else "add",
                ITEM_CHANGE_RATE_LIMIT_MESSAGE,
            )
            return
        if isinstance(packet, ItemDeletePacket) and not self._consume_rate_limit(
            client, "item_changes"
        ):
            await self.item_runtime.send_result(
                client, False, "delete", ITEM_CHANGE_RATE_LIMIT_MESSAGE, packet.itemId
            )
            return
        if isinstance(packet, ItemUpdatePacket) and not self._consume_rate_limit(
            client, "item_updates"
        ):
            await self.item_runtime.send_result(
                client,
                False,
                "update",
                ITEM_CHANGE_RATE_LIMIT_MESSAGE,
                packet.itemId,
                request_id=packet.requestId,
            )
            return
        if await self.item_runtime.handle_packet(client, packet):
            return

    def _find_by_id(self, client_id: str) -> ClientConnection | None:
        """Resolve a client id to an active connection."""

        for client in self.clients.values():
            if client.id == client_id:
                return client
        return None

    @staticmethod
    def _build_ssl_context(cert: str | None, key: str | None) -> ssl.SSLContext | None:
        """Create TLS server context when cert/key are configured."""

        if not cert or not key:
            return None
        context = ssl.SSLContext(ssl.PROTOCOL_TLS_SERVER)
        context.load_cert_chain(certfile=Path(cert), keyfile=Path(key))
        return context


def run() -> None:
    """CLI entrypoint for running the signaling server process."""

    parser = argparse.ArgumentParser(description="chgrid signaling server")
    parser.add_argument("--config", default="config.toml")
    parser.add_argument("--host", default=None)
    parser.add_argument("--port", type=int, default=None)
    parser.add_argument("--ssl-cert", default=None)
    parser.add_argument("--ssl-key", default=None)
    parser.add_argument("--allow-insecure-ws", action="store_true", default=None)
    parser.add_argument("--bootstrap-admin", action="store_true", default=False)
    args = parser.parse_args()

    config_path = Path(args.config) if args.config else None
    if config_path and not config_path.exists() and args.config == "config.toml":
        config_path = None
    config = load_config(config_path)

    host = args.host or config.server.bind_ip
    port = args.port or config.server.port
    allow_insecure_ws = config.network.allow_insecure_ws
    if args.allow_insecure_ws is True:
        allow_insecure_ws = True

    ssl_cert = (
        args.ssl_cert if args.ssl_cert is not None else config.tls.cert_file or None
    )
    ssl_key = args.ssl_key if args.ssl_key is not None else config.tls.key_file or None
    state_file, auth_db_path = resolve_storage_paths(config, config_path)

    if not allow_insecure_ws and (not ssl_cert or not ssl_key):
        raise SystemExit(
            "TLS is required when insecure ws is disabled. Set tls.cert_file/tls.key_file in config.toml."
        )

    auth_secret = os.getenv("CHGRID_AUTH_SECRET", "").strip()
    if not auth_secret:
        raise SystemExit("CHGRID_AUTH_SECRET is required.")
    host_origin = os.getenv("CHGRID_HOST_ORIGIN", "").strip()
    if not host_origin:
        raise SystemExit("CHGRID_HOST_ORIGIN is required.")
    try:
        host_origin = normalize_origin(host_origin, field_name="CHGRID_HOST_ORIGIN")
    except ValueError as exc:
        raise SystemExit(str(exc)) from exc
    livekit_url = os.getenv("LIVEKIT_URL", "").strip()
    if not livekit_url:
        raise SystemExit("LIVEKIT_URL is required.")
    livekit_api_key = os.getenv("LIVEKIT_API_KEY", "").strip()
    livekit_api_secret = os.getenv("LIVEKIT_API_SECRET", "").strip()
    if not livekit_api_key or not livekit_api_secret:
        raise SystemExit("LIVEKIT_API_KEY and LIVEKIT_API_SECRET are required.")
    auth_db_path.parent.mkdir(parents=True, exist_ok=True)

    logging.basicConfig(
        level=getattr(logging, config.logging.level.upper(), logging.INFO),
        format="%(asctime)s %(levelname)s %(name)s %(message)s",
    )
    if args.bootstrap_admin:
        auth_service = AuthService(
            db_path=auth_db_path,
            token_hash_secret=auth_secret,
            password_min_length=config.auth.password_min_length,
            password_max_length=config.auth.password_max_length,
            username_min_length=config.auth.username_min_length,
            username_max_length=config.auth.username_max_length,
        )
        try:
            print(
                "Username rules: "
                f"{auth_service.username_min_length}-{auth_service.username_max_length} chars, "
                "lowercase letters, numbers, underscore, dash."
            )
            print(
                "Password rules: "
                f"{auth_service.password_min_length}-{auth_service.password_max_length} chars."
            )
            if auth_service.has_admin():
                print("An admin account already exists.")
                return

            def prompt_create_admin() -> bool:
                while True:
                    username = input("Admin username: ").strip()
                    normalized_username = normalize_username(username)
                    try:
                        auth_service._validate_username(normalized_username)
                    except AuthError as exc:
                        print(f"Invalid username: {exc}")
                        continue

                    password = getpass("Admin password: ")
                    try:
                        auth_service._validate_password(password)
                    except AuthError as exc:
                        print(f"Invalid password: {exc}")
                        continue

                    password_confirm = getpass("Re-enter admin password: ")
                    if password != password_confirm:
                        print("Passwords do not match.")
                        continue

                    email = input("Admin email (optional): ").strip() or None
                    try:
                        created = auth_service.bootstrap_admin(
                            normalized_username, password, email=email
                        )
                        print(f"Admin created: {created.username}")
                        return True
                    except AuthError as exc:
                        print(f"Could not create admin: {exc}")
                        if auth_service.has_admin():
                            return False

            def prompt_promote_existing_admin() -> bool:
                users = auth_service.list_users_for_admin()
                if not users:
                    print("No existing users found; create a new admin instead.")
                    return False
                print("Existing users:")
                for user in users:
                    print(f"  - {user['username']} ({user['role']}, {user['status']})")
                while True:
                    username = input("Existing username to promote: ").strip()
                    if not username:
                        print("Username is required.")
                        continue
                    try:
                        normalized = normalize_username(username)
                        auth_service.set_user_role(normalized, "admin")
                        print(f"Admin promoted: {normalized}")
                        return True
                    except AuthError as exc:
                        print(f"Could not promote user: {exc}")

            if auth_service.list_users_for_admin():
                print("No admin account found. Choose bootstrap mode:")
                print("  1) Promote existing account to admin")
                print("  2) Create new admin account")
                while True:
                    choice = input("Select [1/2]: ").strip()
                    if choice == "1":
                        if prompt_promote_existing_admin():
                            break
                        print("Falling back to new admin creation.")
                        if prompt_create_admin():
                            break
                        continue
                    if choice == "2":
                        if prompt_create_admin():
                            break
                        continue
                    print("Please select 1 or 2.")
            else:
                prompt_create_admin()
        finally:
            auth_service.close()
        return
    server = SignalingServer(
        host,
        port,
        ssl_cert,
        ssl_key,
        auth_db_path=auth_db_path,
        auth_token_hash_secret=auth_secret,
        password_min_length=config.auth.password_min_length,
        password_max_length=config.auth.password_max_length,
        username_min_length=config.auth.username_min_length,
        username_max_length=config.auth.username_max_length,
        max_message_size=config.network.max_message_bytes,
        state_file=state_file,
        grid_size=config.world.grid_size,
        start_square=config.world.start_square,
        motd=config.server.motd,
        hearing_radius=config.world.hearing_radius,
        structure_presets={
            preset_id: {
                "title": preset.title,
                "movementBlocked": preset.movement_blocked,
                "soundTransmission": preset.sound_transmission,
                "occlusionLowpassHz": preset.occlusion_lowpass_hz,
                "contactSound": preset.contact_sound,
            }
            for preset_id, preset in config.world.structure_presets.items()
        },
        state_save_debounce_ms=config.storage.state_save_debounce_ms,
        state_save_max_delay_ms=config.storage.state_save_max_delay_ms,
        host_origin=host_origin,
        base_path=config.server.base_path,
        grid_name=config.server.grid_name,
        welcome_message=config.server.welcome_message,
        livekit_url=livekit_url,
        livekit_api_key=livekit_api_key,
        livekit_api_secret=livekit_api_secret,
        livekit_room_name=config.livekit.room_name,
        max_carried_items=config.items.max_carried_items,
        max_items_per_user=config.items.max_items_per_user,
        max_sound_upload_bytes=config.sounds.max_upload_bytes,
        rate_limits=config.rate_limits,
    )
    asyncio.run(server.start())
