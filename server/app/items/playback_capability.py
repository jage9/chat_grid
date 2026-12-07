"""Opt item types into one shared playback clock through standard runtime hooks."""

from __future__ import annotations

from typing import TYPE_CHECKING

from .capabilities import ItemCapability
from ..protocol_models.items import WorldItem

if TYPE_CHECKING:
    from .runtime_services import RuntimeServices
    from .runtime_contract import RuntimeHooks


def playback_runtime(
    services: RuntimeServices, kind: str, authored: object
) -> RuntimeHooks:
    """Acquire idle registration; active ownership follows the existing lifecycle."""
    from .runtime_contract import RuntimeHooks

    playback = services.playback
    services.registration.own(playback.declare(kind))

    async def removed(item: WorldItem) -> None:
        if item.type == kind:
            playback.remove(item.id)

    return RuntimeHooks(
        start=lambda: playback.start_owner(kind),
        shutdown=lambda: playback.stop_owner(kind),
        item_removed=removed,
    )


def playback_capability() -> ItemCapability:
    """Compose shared playback independently of emitter controls or radio metadata."""
    return ItemCapability("playback", runtime_factory=playback_runtime)
