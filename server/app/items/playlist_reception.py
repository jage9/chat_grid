"""Project an existing public item's playhead for an authorized local receiver."""

from __future__ import annotations

from typing import TYPE_CHECKING, Literal

from ..client import ClientConnection
from ..protocol_models.audio import ItemSoundPlayback
from ..protocol_models.items import WorldItem

if TYPE_CHECKING:
    from .runtime_services import RuntimeServices


def received_playlist(
    services: RuntimeServices,
    actor: ClientConnection,
    receiver: WorldItem,
    source_id: str,
    *,
    action: Literal["use", "secondary_use"],
) -> ItemSoundPlayback | None:
    """Read one admitted public source at its live sequence and elapsed time.

    Packages may link several receivers to the same source. Looking up its
    existing playhead gives each receiver the same selection and operator state.
    Call for the current actor when delivering a private action result.
    """
    if (
        services.clients.get(actor.websocket) is not actor
        or not actor.authenticated
        or not actor.world_ready
        or actor.revoked
        or actor.session_replaced
        or services.items.get(receiver.id) is not receiver
        or not any(
            offer.id == action for offer in services.available_actions(actor, receiver)
        )
    ):
        return None
    source = services.items.get(source_id)
    if (
        source is None
        or source.carrierId is not None
        or source.params.get("enabled") is False
        or not services.is_listener_in_range(actor, source)
    ):
        return None
    selected = services.sound_playback(source)
    return (
        selected if selected and selected.kind == "playlist" and selected.url else None
    )
