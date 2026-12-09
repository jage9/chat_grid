"""Compose a listener-authorized readout of a shared source."""

from __future__ import annotations

from typing import TYPE_CHECKING
from ....item_types import ItemUseResult
from ....models import WorldItem
from ....client import ClientConnection
from ...capabilities import CapabilityActions, ItemCapability
from ...playlist_reception import received_playlist
from ...text_capability import TextPolicy, text_capability
from ..plugin_helpers import build_item_module
from . import definition

if TYPE_CHECKING:
    from ...runtime_contract import RuntimeHooks
    from ...runtime_services import RuntimeServices


def unavailable(item: WorldItem, nickname: str) -> ItemUseResult:
    """Speak only to the operator when no admitted source is playing."""
    return ItemUseResult(
        "No linked playlist is available here.", "", play_use_sound=False
    )


def hint(item: WorldItem, nickname: str) -> ItemUseResult:
    """Point the operator at the secondary use, which reads the linked playlist."""
    return ItemUseResult(
        "Use this waypoint's secondary action to hear its linked playlist.",
        "",
        play_use_sound=False,
    )


def readout(services: RuntimeServices, kind: str, authored: object) -> RuntimeHooks:
    """Share the source playhead and deliver its metadata only to the requesting actor."""
    from ...runtime_contract import RuntimeHooks

    async def receive(
        services: RuntimeServices, actor: ClientConnection, item: WorldItem
    ) -> bool:
        playback = received_playlist(
            services, actor, item, item.params["sourceItemId"], action="secondary_use"
        )
        if playback is None:
            return False
        await services.send_result(
            actor,
            True,
            "secondary_use",
            f"{playback.entryName}, {playback.elapsedMs // 1000} seconds elapsed.",
            item.id,
        )
        return True

    async def shutdown() -> None:
        """The source owns scheduling and transport state."""

    return RuntimeHooks(shutdown=shutdown, before_secondary_use=receive)


ITEM_TYPE_PLUGIN = {
    "type": "listening_waypoint",
    "order": 80,
    "module": build_item_module(
        definition,
        capabilities=(
            text_capability(
                "sourceItemId",
                TextPolicy(
                    128,
                    "Enter an item ID.",
                    "Item IDs have up to 128 characters.",
                    strip=True,
                ),
                metadata={
                    "sourceItemId": {
                        "label": "Playlist source item ID",
                        "valueType": "text",
                        "maxLength": 128,
                        "tooltip": "Choose the ground item whose playlist this waypoint follows.",
                    }
                },
            ),
            ItemCapability(
                "linked-readout",
                actions=CapabilityActions(
                    use_item=hint, secondary_use_item=unavailable
                ),
                runtime_factory=readout,
            ),
        ),
    ),
}
