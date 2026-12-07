"""Grid-settings projection and commits against the current actor and revision."""

from __future__ import annotations

import logging
from collections.abc import Awaitable, Callable
from dataclasses import dataclass

from ..client import ClientConnection
from ..delivery import Delivery
from ..grid_settings import GridSettings
from ..protocol_models.commands import GridSettingsPacket, GridSettingsResultPacket

LOGGER = logging.getLogger("chgrid.server")


@dataclass(frozen=True)
class GridSettingsServices:
    """Only the live collaborators needed to project or commit durable settings."""

    settings: GridSettings
    delivery: Delivery
    refresh_permissions: Callable[[ClientConnection], list[str]]
    can_edit: Callable[[ClientConnection], bool]
    storage_available: Callable[[], bool]
    apply_settings: Callable[[], None]
    publish_branding: Callable[[], Awaitable[None]]


class GridSettingsDomain:
    """Own settings requests while GridSettings remains the sole value owner."""

    def __init__(self, services: GridSettingsServices) -> None:
        self.services = services

    async def handle(
        self, client: ClientConnection, packet: GridSettingsPacket
    ) -> None:
        """Recheck current grants, then project or durably accept one versioned edit."""
        services = self.services
        settings = services.settings
        result = GridSettingsResultPacket(
            requestId=packet.requestId,
            action=packet.action,
            ok=False,
            message="Not authorized to edit grid settings.",
        )
        services.refresh_permissions(client)
        if not services.can_edit(client):
            await services.delivery.send(client, result)
            return
        result.message = "Grid settings."
        result.ok = True
        if packet.action == "set":
            try:
                if not services.storage_available():
                    raise ValueError("Grid settings storage is unavailable.")
                value = settings.set(
                    packet.field or "", packet.value, packet.expectedRevision
                )
                services.apply_settings()
                field = next(
                    entry for entry in settings.fields() if entry["id"] == packet.field
                )
                result.message = f"{field['label']}: {value or 'blank'}."
                if packet.field in {"gridName", "welcomeMessage"}:
                    await services.publish_branding()
            except ValueError as exc:
                result.ok = False
                result.message = str(exc)
            except OSError:
                LOGGER.exception("grid settings save failed actor=%s", client.user_id)
                result.ok = False
                result.message = "Grid settings could not be saved. Please try again."
        result.revision = settings.revision
        result.fields = settings.fields()
        result.values = settings.values()
        await services.delivery.send(client, result)
