"""Compact landing selection and timing for user/item list teleport intents."""

from __future__ import annotations

import math
from collections.abc import Callable
from dataclasses import dataclass

from .client import ClientConnection
from .item_geometry import nearest_item_cell
from .item_catalog import ITEM_TYPE_LABELS
from .delivery import Delivery
from .protocol_models.items import WorldItem
from .protocol_models.player import TeleportToPacket, TeleportTargetResultPacket
from .platform_service import PlatformService
from .teleport_runtime import TeleportDestination, TeleportRuntime


@dataclass(frozen=True)
class TeleportTargetCallbacks:
    """Existing world services used for target resolution and generic travel."""

    delivery: Delivery
    platforms: PlatformService
    teleport: TeleportRuntime
    get_user: Callable[[str], ClientConnection | None]
    get_item: Callable[[str], WorldItem | None]
    incline_landing: Callable[[ClientConnection], TeleportDestination | None]


class TeleportTargetRuntime:
    """Resolve one list selection without trusting client coordinates or timing."""

    def __init__(self, callbacks: TeleportTargetCallbacks) -> None:
        """Reuse the world's shared teleport runtime and authoritative stores."""
        self.callbacks = callbacks

    async def handle(self, actor: ClientConnection, packet: TeleportToPacket) -> None:
        """Validate, freeze and begin travel, then acknowledge acceptance or error."""
        result = TeleportTargetResultPacket(ok=False, requestId=packet.requestId)
        try:
            result.ok, result.message = await self._travel_to_item(
                actor, packet.targetId
            )
        except ValueError as exc:
            result.message = str(exc)
        await self.callbacks.delivery.send(actor, result)

    def live_user(self, user_id: str) -> ClientConnection | None:
        """Find the live world connection for a user-list entry."""
        target = self.callbacks.get_user(user_id)
        if (
            target is None
            or not target.authenticated
            or not target.world_ready
            or target.revoked
        ):
            return None
        return target

    def user_travel_denial(
        self, actor: ClientConnection, target: ClientConnection
    ) -> str | None:
        """Return the current actor, target, and landing refusal for user travel."""
        if actor is target:
            return "Already here."
        return self._actor_error(actor) or self._landing_error(
            actor, self._user_destination(target)
        )

    async def travel_to_user(
        self, actor: ClientConnection, user_id: str
    ) -> tuple[bool, str]:
        """Recheck eligibility and begin user travel without choosing client coordinates."""
        target = self.live_user(user_id)
        if target is None:
            return False, "That user is no longer connected."
        error = self.user_travel_denial(actor, target)
        if error is not None:
            return False, error

        def target_check() -> str | None:
            if self.live_user(user_id) is not target:
                return "That user is no longer connected."
            return None

        return await self._begin_travel(
            actor, self._user_destination(target), target.nickname, target_check
        )

    async def _travel_to_item(
        self, actor: ClientConnection, item_id: str
    ) -> tuple[bool, str]:
        """Apply existing item-list travel behavior and its landing checks."""
        actor_error = self._actor_error(actor)
        if actor_error is not None:
            return False, actor_error
        item = self.callbacks.get_item(item_id)
        if item is None:
            return False, "Item not found."
        destination = item_teleport_landing(actor, item, self.callbacks.platforms)
        label = f"{item.title} ({ITEM_TYPE_LABELS.get(item.type, item.type)})"
        error = self._landing_error(actor, destination)
        if error is not None:
            return False, error
        return await self._begin_travel(
            actor, destination, label, lambda: self._item_error(item_id)
        )

    async def _begin_travel(
        self,
        actor: ClientConnection,
        destination: TeleportDestination,
        label: str,
        target_check: Callable[[], str | None],
    ) -> tuple[bool, str]:
        origin = (actor.x, actor.y, actor.z)

        def arrival_check() -> str | None:
            if (
                not self.callbacks.platforms.contains(*origin)
                and self.callbacks.incline_landing(actor) is None
            ):
                return "The starting square no longer has a platform."
            return target_check()

        ok = await self.callbacks.teleport.begin(
            actor,
            destination,
            duration_ms=list_teleport_duration(origin, destination),
            style="travel",
            arrival_check=arrival_check,
            completion_message=f"Moved to {label}.",
        )
        return (True, "") if ok else (False, "Could not start teleporting.")

    def _actor_error(self, actor: ClientConnection) -> str | None:
        if actor.elevator_id is not None:
            return "Exit the elevator before teleporting."
        if self.callbacks.teleport.is_active(actor):
            return "You are already in a teleport transition."
        return None

    def _user_destination(self, target: ClientConnection) -> TeleportDestination:
        """Resolve an incline rider to the nearest endpoint, otherwise its square."""
        return self.callbacks.incline_landing(target) or (
            target.x,
            target.y,
            target.z,
        )

    def _landing_error(
        self, actor: ClientConnection, destination: TeleportDestination
    ) -> str | None:
        # A rider mid-ramp can share coordinates with the floor below.
        if (
            destination == (actor.x, actor.y, actor.z)
            and self.callbacks.incline_landing(actor) is None
        ):
            return "Already here."
        return self.callbacks.teleport.destination_error(destination)

    def _item_error(self, item_id: str) -> str | None:
        item = self.callbacks.get_item(item_id)
        if item is None:
            return "Item not found."
        if item.carrierId is not None:
            return "That item is being carried."
        return None


def item_teleport_landing(
    actor: ClientConnection, item: WorldItem, platforms: PlatformService
) -> TeleportDestination:
    """Find the nearest allowed occupied square across all of the item's elevations."""
    if item.carrierId is not None:
        raise ValueError("That item is being carried.")
    nearest: TeleportDestination | None = None
    shortest = math.inf
    for platform in platforms.platforms.values():
        if not platform.teleportable:
            continue
        cell = nearest_item_cell(item, actor.x, actor.y, platform.z, platform=platform)
        if cell is None:
            continue
        x, y = cell
        distance = (x - actor.x) ** 2 + (y - actor.y) ** 2 + (platform.z - actor.z) ** 2
        if distance < shortest:
            nearest, shortest = (x, y, platform.z), distance
    if nearest is None:
        raise ValueError("No platform allows teleporting to this item.")
    return nearest


def list_teleport_duration(
    origin: TeleportDestination, destination: TeleportDestination
) -> int:
    """Preserve list travel at twenty squares per second, capped at three seconds."""
    return max(1, min(3000, round(math.dist(origin, destination) / 20 * 1000)))
