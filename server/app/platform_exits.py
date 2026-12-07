"""Resolve platform connections once for walking and navigation announcements."""

from __future__ import annotations

from dataclasses import dataclass
from typing import TYPE_CHECKING, Protocol

from .client import ClientConnection
from .protocol_models.spaces import Incline, Platform
from .movement import COMPASS_NAMES, COMPASS_STEPS

if TYPE_CHECKING:
    from .incline_service import InclineService
    from .platform_service import PlatformService
    from .structure_service import StructureService
    from .travelator_service import TravelatorService


class WorldSurfaces(Protocol):
    """The geometry services that decide where a player can stand and step."""

    @property
    def platform_service(self) -> PlatformService: ...

    @property
    def incline_service(self) -> InclineService: ...

    @property
    def structure_service(self) -> StructureService: ...

    @property
    def travelator_service(self) -> TravelatorService: ...


@dataclass(frozen=True)
class PlatformExit:
    """One reachable neighboring platform and its direction from the traveler."""

    platform: Platform
    dx: int
    dy: int

    @property
    def label(self) -> str:
        """Name the destination platform and the direction needed to reach it."""
        direction = COMPASS_NAMES[COMPASS_STEPS.index((self.dx, self.dy))]
        return f"{self.platform.name}, {direction}"


def exact_incline_square(server: WorldSurfaces, actor: ClientConnection) -> bool:
    """Require a climb step to coincide with a whole platform cell."""
    riding = server.incline_service.position(actor)
    if riding is None:
        return True
    incline, progress = riding
    return incline.is_whole_step(progress)


def can_step_to_platform(
    server: WorldSurfaces, actor: ClientConnection, dx: int, dy: int
) -> bool:
    """Check surface support; the movement handler separately applies walls."""
    return exact_incline_square(server, actor) and server.platform_service.valid_step(
        actor.x, actor.y, actor.z, actor.x + dx, actor.y + dy
    )


def reachable_platform_exits(
    server: WorldSurfaces, actor: ClientConnection
) -> list[PlatformExit]:
    """Offer each neighboring platform once, preferring cardinal exits."""
    if actor.elevator_id is not None or not exact_incline_square(server, actor):
        return []
    current = (
        None
        if server.incline_service.position(actor) is not None
        else server.platform_service.platform_at(actor.x, actor.y, actor.z)
    )
    found: dict[str, PlatformExit] = {}
    for dx, dy in (*COMPASS_STEPS[::2], *COMPASS_STEPS[1::2]):
        target = server.platform_service.platform_at(
            actor.x + dx, actor.y + dy, actor.z
        )
        if (
            target is None
            or target.id in found
            or current is not None
            and target.id == current.id
            or not can_step_to_platform(server, actor, dx, dy)
            or server.structure_service.blocking_wall_for_move(
                x=actor.x,
                y=actor.y,
                z=actor.z,
                next_x=actor.x + dx,
                next_y=actor.y + dy,
            )
            is not None
        ):
            continue
        found[target.id] = PlatformExit(target, dx, dy)
    return list(found.values())


def incline_entry_for_step(
    server: WorldSurfaces, actor: ClientConnection, dx: int, dy: int
) -> tuple[Incline, int] | None:
    """Find an unambiguous exact climb step next to a supported landing."""
    if (
        server.platform_service.contains(actor.x + dx, actor.y + dy, actor.z)
        or max(abs(dx), abs(dy)) != 1
    ):
        return None
    candidates = [
        (incline, progress)
        for incline, progress, entry_dx, entry_dy in reachable_incline_entries(
            server, actor, check_walls=False
        )
        if (entry_dx, entry_dy) == (dx, dy)
    ]
    return candidates[0] if len(candidates) == 1 else None


def reachable_incline_entries(
    server: WorldSurfaces,
    actor: ClientConnection,
    *,
    check_walls: bool = True,
    include_closed: bool = False,
) -> list[tuple[Incline, int, int, int]]:
    """Find neighboring climb steps, omitting ambiguous or closed entries by default."""
    if (
        actor.elevator_id is not None
        or server.incline_service.position(actor) is not None
        or not server.platform_service.contains(actor.x, actor.y, actor.z)
    ):
        return []
    candidates: dict[tuple[int, int], list[tuple[Incline, int, int, int]]] = {}
    for incline in server.incline_service.inclines.values():
        difference = 10 * actor.z - incline.tenths_at(0)
        rise = abs(incline.heightChangeTenths)
        if difference < 0 or difference % rise:
            continue
        progress = difference // rise
        if progress > incline.travelSteps or (
            not include_closed and not incline.allows_entry_at(progress)
        ):
            continue
        x, y = incline.horizontal_tenths_at(progress)
        if x % 10 or y % 10:
            continue
        dx, dy = x // 10 - actor.x, y // 10 - actor.y
        if (
            (dx, dy) not in COMPASS_STEPS
            or server.platform_service.contains(x // 10, y // 10, actor.z)
            or dx != 0
            and dy != 0
            and not (
                server.platform_service.contains(actor.x + dx, actor.y, actor.z)
                and server.platform_service.contains(actor.x, actor.y + dy, actor.z)
            )
            or check_walls
            and server.structure_service.blocking_wall_for_move(
                x=actor.x, y=actor.y, z=actor.z, next_x=x // 10, next_y=y // 10
            )
            is not None
        ):
            continue
        candidates.setdefault((dx, dy), []).append((incline, progress, dx, dy))
    return [group[0] for group in candidates.values() if len(group) == 1]
