"""Arm an item use through an indexed crossing and ordinary action validation."""

from __future__ import annotations

from collections.abc import Callable
from typing import TYPE_CHECKING

from ..acoustics import AcousticPoint
from ..client import ClientConnection
from ..protocol_models.items import WorldItem
from ..runtime_tasks import RuntimeTasks
from ..world_events import WorldEvent

if TYPE_CHECKING:
    from .runtime_services import RuntimeServices


def watch_item_use(
    services: RuntimeServices,
    work: RuntimeTasks,
    actor: ClientConnection,
    item: WorldItem,
    expected_version: int,
) -> Callable[[], None]:
    """Register an enter trigger after consent; its owner retires the watch and task."""
    key = item.id, actor.id

    def point() -> AcousticPoint | None:
        current = services.items.get(item.id)
        return (
            AcousticPoint(*services.get_sound_source(item)) if current is item else None
        )

    async def crossed(event: WorldEvent) -> None:
        if event.kind == "enter" and event.entity_id == actor.id:
            work.spawn(key, services.perform_item_use(actor, item.id, expected_version))

    return services.proximity.watch(
        "session:" + actor.id,
        f"use:{item.type}:{item.id}:{actor.id}",
        source_id=item.id,
        point=point,
        radius=0,
        callback=crossed,
        source_actor=lambda: (
            item.carrierId if services.items.get(item.id) is item else None
        ),
    )
