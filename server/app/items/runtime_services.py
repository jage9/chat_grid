"""Explicit service capabilities exposed to item runtime packages."""

from __future__ import annotations

from collections.abc import Callable, Iterable, Coroutine, Mapping
from dataclasses import dataclass, replace
from typing import TYPE_CHECKING, Any
from types import MappingProxyType
from websockets.asyncio.server import ServerConnection
from ..client import ClientConnection, RateLimitName
from ..delivery import Delivery
from ..item_service import ItemService
from ..item_sessions import ItemSessions
from ..protocol_models.audio import ItemSoundPlayback
from ..protocol_models.items import ItemActionDescriptor, WorldItem
from ..item_playback_runtime import ItemPlaybackRuntime
from ..platform_service import PlatformService
from .runtime_registration import (
    RuntimeRegistration,
    RegisteredEvents,
    RegisteredProximity,
)

if TYPE_CHECKING:
    from ..item_runtime import ItemRuntime


@dataclass(frozen=True)
class RuntimeServices:
    """Authorized operations and world services, without server/dispatcher access.

    Package constructors continue to consume narrower Clock/Piano/Radio host
    protocols. This bundle is the factory boundary, not a mutation dispatcher.
    """

    delivery: Delivery
    registration: RuntimeRegistration
    events: RegisteredEvents
    proximity: RegisteredProximity
    perform_item_use: Callable[[ClientConnection, str, int], Coroutine[Any, Any, None]]
    item_service: ItemService
    item_sessions: ItemSessions
    playback: ItemPlaybackRuntime
    clients: Mapping[ServerConnection, ClientConnection]
    platform_service: PlatformService
    client_has_permission: Callable[[ClientConnection, str], bool]
    consume_rate_limit: Callable[[ClientConnection, RateLimitName], bool]
    item_is_on_client_square: Callable[[WorldItem, ClientConnection], bool]
    available_actions: Callable[
        [ClientConnection, WorldItem], list[ItemActionDescriptor]
    ]
    request_state_save: Callable[[], None]
    broadcast_item: Callable[[WorldItem], Coroutine[Any, Any, None]]
    send_result: Callable[..., Coroutine[Any, Any, None]]
    send_item_text: Callable[..., Coroutine[Any, Any, None]]
    get_client_by_id: Callable[[str], ClientConnection | None]
    iter_clients: Callable[[], Iterable[ClientConnection]]
    get_sound_source: Callable[[WorldItem], tuple[float, float, float, str]]
    get_emit_range: Callable[[WorldItem], int]
    floor_name: Callable[[int, int, int], str]
    persist_client_position: Callable[[ClientConnection], None]
    has_listener_in_range: Callable[[WorldItem], bool]
    is_listener_in_range: Callable[[ClientConnection, WorldItem], bool]
    sound_playback: Callable[[WorldItem], ItemSoundPlayback | None]
    playback_source_failed: Callable[[WorldItem, int], Coroutine[Any, Any, None]]
    playback_duration_verified: Callable[
        [WorldItem, int, float], Coroutine[Any, Any, None]
    ]

    @property
    def items(self) -> Mapping[str, WorldItem]:
        """Read the current mapping after restoration, rather than retaining an old world."""
        return MappingProxyType(self.item_service.items)

    def for_registration(self, registration: RuntimeRegistration) -> RuntimeServices:
        """Give one package its own registration ownership without retaining old world maps."""
        return replace(
            self,
            registration=registration,
            events=self.events.scoped(registration),
            proximity=self.proximity.scoped(registration),
        )


def runtime_services(host: ItemRuntime) -> RuntimeServices:
    """Bind the dispatcher once; packages receive only the explicit operations above."""
    registration = RuntimeRegistration("item-runtime")
    return RuntimeServices(
        delivery=host.delivery,
        registration=registration,
        events=RegisteredEvents(host.host.world_events, registration),
        proximity=RegisteredProximity(host.host.proximity, registration),
        perform_item_use=host.perform_item_use,
        item_service=host.item_service,
        item_sessions=host.item_sessions,
        playback=host.playback,
        clients=MappingProxyType(host.clients),
        platform_service=host.host.platform_service,
        client_has_permission=host.client_has_permission,
        consume_rate_limit=host.consume_rate_limit,
        item_is_on_client_square=host.item_is_on_client_square,
        available_actions=host.available_actions,
        request_state_save=host.request_state_save,
        broadcast_item=host.broadcast_item,
        send_result=host.send_result,
        send_item_text=host.send_item_text,
        get_client_by_id=host.get_client_by_id,
        iter_clients=host.iter_clients,
        get_sound_source=host.get_sound_source,
        get_emit_range=host.get_emit_range,
        floor_name=host.floor_name,
        persist_client_position=lambda client: host.host._persist_client_position(
            client, force=True
        ),
        has_listener_in_range=host.has_listener_in_range,
        is_listener_in_range=host.is_listener_in_range,
        sound_playback=host.sound_playback,
        playback_source_failed=host.playback_source_failed,
        playback_duration_verified=host.playback_duration_verified,
    )
