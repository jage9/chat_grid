"""Typed runtime callbacks validated once at the package registration boundary."""

from __future__ import annotations

from collections.abc import Awaitable, Callable
from dataclasses import dataclass, fields
from inspect import signature, iscoroutinefunction
from ..client import ClientConnection
from ..protocol_models.envelope import ClientPacket
from ..protocol_models.items import WorldItem
from ..client import ItemSession
from ..protocol_models.audio import ElevatorAcousticPhase
from ..item_types import ItemUseResult
from ..platform_service import PlatformService
from .runtime_services import RuntimeServices
from .runtime_packets import RuntimePacket
from ..world_events import RuntimeSubscription

PacketHandler = Callable[[ClientConnection, ClientPacket], Awaitable[None]]


@dataclass(frozen=True)
class RuntimeHooks:
    """Explicit optional hooks; callbacks retain domain-specific validation and commits."""

    shutdown: Callable[[], Awaitable[None]]
    custom_packets: Callable[[RuntimeServices], tuple[RuntimePacket, ...]] | None = None
    event_subscriptions: (
        Callable[[RuntimeServices], tuple[RuntimeSubscription, ...]] | None
    ) = None
    start: Callable[[], Awaitable[None] | None] | None = None
    prepare_disconnect: Callable[[ClientConnection], None] | None = None
    recovery_position: (
        Callable[[ClientConnection], tuple[int, int, int] | None] | None
    ) = None
    refresh_controls: Callable[[ClientConnection], Awaitable[None]] | None = None
    acoustic_phase: Callable[[WorldItem], ElevatorAcousticPhase | None] | None = None
    client_disconnected: Callable[[ClientConnection], Awaitable[None]] | None = None
    session_closed: (
        Callable[[ClientConnection, ItemSession], Awaitable[None]] | None
    ) = None
    item_removed: Callable[[WorldItem], Awaitable[None]] | None = None
    prepare_add: Callable[[ClientConnection, WorldItem], None] | None = None
    prepare_duplicate: Callable[[ClientConnection, WorldItem], None] | None = None
    commit_duplicate: Callable[[WorldItem], None] | None = None
    placement_position: Callable[[WorldItem], tuple[int, int, int]] | None = None
    delete_error: Callable[[WorldItem], str | None] | None = None
    project_item: Callable[[WorldItem], dict] | None = None
    handle_use: Callable[[ClientConnection, WorldItem], Awaitable[None]] | None = None
    after_use: (
        Callable[[RuntimeServices, ClientConnection, WorldItem], Awaitable[bool]] | None
    ) = None
    before_secondary_use: (
        Callable[[RuntimeServices, ClientConnection, WorldItem], Awaitable[bool]] | None
    ) = None
    packet_handlers: Callable[[RuntimeServices], dict[type, PacketHandler]] | None = (
        None
    )
    validate_update: (
        Callable[[RuntimeServices, WorldItem, WorldItem, dict], None] | None
    ) = None
    commit_update: Callable[[WorldItem, WorldItem], str | None] | None = None
    clear_playing_metadata: Callable[[WorldItem], None] | None = None
    validate_placement: Callable[[WorldItem, PlatformService], None] | None = None
    schedule_result: (
        Callable[[ClientConnection, WorldItem, ItemUseResult], None] | None
    ) = None


def bind_runtime_hooks(runtime: object) -> RuntimeHooks:
    """Reject malformed callback ownership/signatures before any runtime is started."""
    arity = {
        "custom_packets": 1,
        "event_subscriptions": 1,
        "shutdown": 0,
        "start": 0,
        "prepare_disconnect": 1,
        "recovery_position": 1,
        "refresh_controls": 1,
        "acoustic_phase": 1,
        "client_disconnected": 1,
        "session_closed": 2,
        "item_removed": 1,
        "prepare_add": 2,
        "prepare_duplicate": 2,
        "commit_duplicate": 1,
        "placement_position": 1,
        "delete_error": 1,
        "project_item": 1,
        "handle_use": 2,
        "after_use": 3,
        "before_secondary_use": 3,
        "packet_handlers": 1,
        "validate_update": 4,
        "commit_update": 2,
        "clear_playing_metadata": 1,
        "validate_placement": 2,
        "schedule_result": 3,
    }
    async_hooks = {
        "client_disconnected",
        "session_closed",
        "refresh_controls",
        "item_removed",
        "handle_use",
        "after_use",
        "before_secondary_use",
    }
    callbacks = {}
    for field in fields(RuntimeHooks):
        callback = getattr(runtime, field.name, None)
        if callback is None and field.name != "shutdown":
            continue
        if not callable(callback):
            raise TypeError(f"Runtime hook {field.name} must be callable")
        try:
            signature(callback).bind(*(object() for _ in range(arity[field.name])))
        except (TypeError, ValueError) as error:
            raise TypeError(f"Invalid runtime hook signature: {field.name}") from error
        if field.name in async_hooks and not iscoroutinefunction(callback):
            raise TypeError(f"Runtime hook {field.name} must be asynchronous")
        callbacks[field.name] = callback
    return RuntimeHooks(**callbacks)
