"""Canonical item target identity and order for player interaction controls."""

from collections.abc import Iterable, Iterator
from functools import cached_property
from typing import TYPE_CHECKING

from .client import ClientConnection
from .item_geometry import nearest_item_cell
from .models import WorldItem, ItemActionDescriptor
from .door_actions import available_actions as door_actions

if TYPE_CHECKING:
    from .item_runtime import ItemRuntime


PURPOSE_ACTIONS = {
    "edit": {"edit"},
    "manage": {"delete", "duplicate", "transfer", "hand"},
    "pickup": {"pickup", "drop"},
    "use": {"use"},
    "secondaryUse": {"secondary_use"},
    "inspect": set(),
}

PURPOSE_TEXT = {
    "edit": ("Edit item", "No editable items."),
    "manage": ("Item actions", "No manageable items."),
    "pickup": ("Pick up or drop", "No items to pick up or drop."),
    "use": ("Use", "No usable items here."),
    "secondaryUse": ("Secondary action", "No secondary actions here."),
    "inspect": ("Inspect item", "No item to inspect."),
}


class ItemTargetProjection:
    """Reuse live eligibility facts only for one synchronous projection request."""

    def __init__(self, runtime: "ItemRuntime", actor: ClientConnection) -> None:
        self.runtime = runtime
        self.actor = actor
        self.items = tuple(runtime.items.values())
        self._actions: dict[str, list[ItemActionDescriptor]] = {}

    @cached_property
    def owned_item_count(self) -> int:
        """Count account ownership once for creation and duplication choices."""
        return (
            self.runtime._owned_item_count(self.actor.user_id)
            if self.actor.user_id
            else 0
        )

    @cached_property
    def carried_items(self) -> list[WorldItem]:
        """Resolve carrying slots once for all candidate pickup choices."""
        return self.runtime.item_service.find_carried_items(self.actor.id)

    @cached_property
    def nearby(self) -> list[WorldItem]:
        """Retain the canonical held-first interaction order."""
        return nearby_items(self.items, self.actor)

    @cached_property
    def doors(self) -> list[dict]:
        """Resolve doors with the same eligibility rules as their runtime."""
        return door_actions(self.runtime.host.structure_service, self.actor)

    def actions(self, item: WorldItem) -> list[ItemActionDescriptor]:
        """Evaluate an item's available actions at most once in this request."""
        if item.id not in self._actions:
            self._actions[item.id] = self.runtime.available_actions(
                self.actor, item, projection=self
            )
        return self._actions[item.id]

    def has_nearby_action(self, action: str) -> bool:
        """Stop as soon as a nearby candidate permits the given action."""
        return any(
            row.id == action for item in self.nearby for row in self.actions(item)
        )

    def has_target(self, purpose: str) -> bool:
        """Answer menu availability without materializing the command's target list."""
        return next(self.targets(purpose), None) is not None

    def targets(self, purpose: str) -> Iterator[dict]:
        """Yield the exact ordered choices used by menu checks and full pickers."""
        if purpose in {"use", "secondaryUse"}:
            for door in self.doors:
                label = (
                    door.get("secondaryLabel")
                    if purpose == "secondaryUse"
                    else door["label"]
                )
                if label is not None:
                    yield {
                        "id": f"door/{door['structureId']}/{door['doorId']}",
                        "kind": "door",
                        "label": label,
                        "tooltip": "Enter operates this door. Shift+Enter locks or unlocks it.",
                        "door": door,
                    }
        candidates = self.items if purpose in {"edit", "manage"} else self.nearby
        for item in candidates:
            if purpose != "inspect" and not any(
                row.id in PURPOSE_ACTIONS[purpose] for row in self.actions(item)
            ):
                continue
            yield {
                "id": f"item/{item.id}",
                "kind": "item",
                "itemId": item.id,
                "label": f"{item.title}, {item.x}, {item.y}, {item.z}",
                "tooltip": "Enter selects this item.",
            }

    def selection(self, purpose: str) -> dict:
        """Materialize a picker with shared ordering, feedback and cabin default."""
        title, empty = PURPOSE_TEXT[purpose]
        targets = list(self.targets(purpose))
        default = next(
            (
                target["id"]
                for target in targets
                if self.actor.elevator_id
                and purpose in {"use", "secondaryUse"}
                and target.get("itemId") == self.actor.elevator_id
            ),
            None,
        )
        return {
            "purpose": purpose,
            "title": title,
            "emptyMessage": empty,
            "targets": targets,
            "defaultTargetId": default,
        }


def nearby_items(
    items: Iterable[WorldItem], actor: ClientConnection
) -> list[WorldItem]:
    """Order held items first and suppress floor interactions from inside a cabin."""
    held = []
    placed = []
    for item in items:
        if item.carrierId == actor.id:
            held.append(item)
        elif item.carrierId is None and (
            item.id == actor.elevator_id
            if actor.elevator_id
            else nearest_item_cell(item, actor.x, actor.y, actor.z)
            == (actor.x, actor.y)
        ):
            placed.append(item)
    return held + placed
