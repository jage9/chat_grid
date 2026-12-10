"""Item persistence, hydration, and local mutation helpers."""

from __future__ import annotations

import json
import logging
import time
import uuid
from copy import deepcopy
from collections.abc import Callable, Iterator
from pathlib import Path
from .client import ClientConnection
from types import MappingProxyType
from inspect import isawaitable, iscoroutine
from typing import cast
from .items.registry import item_datasets
from .world_dataset import DurableService, ItemDataset, Store
from .item_catalog import get_item_definition, is_known_item_type
from .item_geometry import (
    item_bounds,
    item_occupies_cell,
    move_item,
    validate_item_bounds,
)
from .protocol_models.items import PersistedWorldItem, WorldItem
from .item_type_handlers import get_item_type_handler
from .legacy_items import upgrade_legacy_item
from .platform_service import PlatformService
from .state_files import read_state_text, set_aside_unreadable, write_json_atomic

LOGGER = logging.getLogger("chgrid.server")


class MissingItemTypeError(ValueError):
    """A saved item requires a package that is unavailable on this grid."""


def parse_item_records(raw: object) -> list[PersistedWorldItem]:
    """Decode saved records and require their definitions before hydration."""
    if not isinstance(raw, list):
        raise ValueError("Item state must be a list.")
    records = [
        upgrade_legacy_item(PersistedWorldItem.model_validate(entry)) for entry in raw
    ]
    for record in records:
        if not is_known_item_type(record.type):
            raise MissingItemTypeError(
                f"Saved items require the missing item type '{record.type}'."
            )
    return records


class ItemService:
    """Owns world-item storage, lifecycle, and persistence to disk."""

    def __init__(
        self, state_file: Path | None = None, *, geometry: PlatformService | None = None
    ):
        """Create service and eagerly load persisted state when configured."""

        self.state_file = state_file
        self.geometry = geometry
        self.dataset_specs = item_datasets()
        self._dataset_directory = state_file.parent if state_file is not None else None
        if state_file and any(
            spec.filename.casefold() == state_file.name.casefold()
            for spec in self.dataset_specs
        ):
            raise ValueError("A package dataset conflicts with the item state file.")
        self._package_data: dict[ItemDataset, DurableService] = {}
        self.items: dict[str, WorldItem] = {}
        self.resting_positions: dict[str, tuple[int, int, int]] = {}
        # Items held by accounts that are not connected, out of the live world.
        self.stowed: dict[str, list[WorldItem]] = {}
        # The account behind a live carrier id, while that carrier is connected.
        self.carrier_account: Callable[[str], str | None] | None = None
        # Elevators saved as items, set aside for World Builder to convert.
        # Any that cannot convert yet are saved back unchanged.
        self.legacy_elevators: list[dict] = []
        self.load_state()

    def dataset(self, spec: ItemDataset[Store]) -> Store:
        """Resolve one installed package's store at the current live or staging path."""
        if spec not in self.dataset_specs:
            raise KeyError(f"Unregistered item dataset: {spec.name}.")
        if spec not in self._package_data:
            path = (
                self._dataset_directory / spec.filename
                if self._dataset_directory
                else None
            )
            service = spec.create(path)
            if isawaitable(service):
                if iscoroutine(service):
                    service.close()
                raise TypeError(
                    "Package dataset constructors must return a synchronous durable service."
                )
            if not isinstance(service, DurableService):
                raise TypeError("Package datasets require a durable service.")
            self._package_data[spec] = service
        return cast(Store, self._package_data[spec])

    @staticmethod
    def now_ms() -> int:
        """Return current Unix time in milliseconds."""

        return int(time.time() * 1000)

    def default_item(self, client: ClientConnection, item_type: str) -> WorldItem:
        """Create a new server-authoritative item at the caller's position."""

        item_def = get_item_definition(item_type)
        now = self.now_ms()
        actor_id = client.user_id or client.id
        actor_name = client.username or client.nickname or actor_id
        return WorldItem(
            id=str(uuid.uuid4()),
            type=item_type,
            title=item_def.default_title,
            x=client.x,
            y=client.y,
            z=client.z,
            createdBy=actor_id,
            createdByName=actor_name,
            updatedBy=actor_id,
            updatedByName=actor_name,
            createdAt=now,
            updatedAt=now,
            version=1,
            capabilities=list(item_def.capabilities),
            useSound=item_def.use_sound,
            emitSound=item_def.emit_sound,
            params=deepcopy(item_def.default_params),
            carrierId=None,
            occupiedOffsets=[
                {"x": offset_x, "y": offset_y}
                for offset_x, offset_y in item_def.occupied_offsets
            ],
        )

    def add_item(self, item: WorldItem) -> None:
        """Insert or replace an item in in-memory state."""

        self.items[item.id] = item
        if not item.carrierId:
            self.resting_positions[item.id] = (item.x, item.y, item.z)

    def remove_item(self, item_id: str) -> None:
        """Remove an item by id when present."""

        if item_id in self.items:
            del self.items[item_id]
        self.resting_positions.pop(item_id, None)

    def all_items(self) -> Iterator[WorldItem]:
        """Every item that exists: those in the world, then those held offline."""

        yield from self.items.values()
        for held in self.stowed.values():
            yield from held

    def find_item(self, item_id: str) -> WorldItem | None:
        """Return an item in the world or held offline, or None once it is gone."""

        return self.items.get(item_id) or next(
            (i for i in self.all_items() if i.id == item_id), None
        )

    def find_carried_items(self, client_id: str) -> list[WorldItem]:
        """Return all items currently carried by one client."""

        return [item for item in self.items.values() if item.carrierId == client_id]

    def items_on_square(self, x: int, y: int, z: int) -> list[WorldItem]:
        """Return non-carried items occupying a specific world coordinate."""

        return [
            item
            for item in self.items.values()
            if item.carrierId is None
            and self.item_occupies_position(item, x=x, y=y, z=z)
        ]

    @staticmethod
    def item_occupies_position(item: WorldItem, *, x: int, y: int, z: int) -> bool:
        """Return whether an item's floor-aware footprint occupies one cell."""

        return item_occupies_cell(item, x, y, z)

    def stow_carried_items(self, client: ClientConnection) -> list[WorldItem]:
        """Take what a leaving account carries out of the world, kept for its return.

        The items keep their identity, quantity, variables and resources; while
        stowed nothing in the world can find, hear or change them.
        """

        held = self.find_carried_items(client.id)
        for item in held:
            del self.items[item.id]
            self.resting_positions.pop(item.id, None)
            item.carrierId = None
        self.stowed.setdefault(client.user_id or client.id, []).extend(held)
        return held

    def unstow_items(self, client: ClientConnection) -> list[WorldItem]:
        """Put an arriving account's stowed items back in its hands."""

        held = self.stowed.pop(client.user_id or "", [])
        for item in held:
            item.carrierId = client.id
            move_item(item, client.x, client.y, client.z)
            self.items[item.id] = item
        return held

    def load_state(self) -> None:
        """Restore items with catalog defaults for missing params and global fields."""

        if not self.state_file:
            return
        try:
            text = read_state_text(self.state_file)
            if text is None:
                return
            raw = json.loads(text)
            self.restore_state(raw)
            LOGGER.info(
                "loaded %d persisted items from %s", len(self.items), self.state_file
            )
        except MissingItemTypeError:
            raise
        except Exception as exc:
            if not set_aside_unreadable(self.state_file, exc):
                self.state_file = None

    def restore_state(self, raw: object) -> None:
        """Validate and hydrate a complete item dataset before replacing it."""

        if isinstance(raw, list):
            self.legacy_elevators = [
                r for r in raw if isinstance(r, dict) and r.get("type") == "elevator"
            ]
            raw = [
                r
                for r in raw
                if not (isinstance(r, dict) and r.get("type") == "elevator")
            ]
        loaded: dict[str, WorldItem] = {}
        stowed: dict[str, list[WorldItem]] = {}
        seen: set[str] = set()
        for persisted in parse_item_records(raw):
            item_def = get_item_definition(persisted.type)
            item = WorldItem(
                id=persisted.id,
                type=persisted.type,
                title=persisted.title,
                x=persisted.x,
                y=persisted.y,
                z=persisted.z,
                endX=persisted.endX,
                endY=persisted.endY,
                endZ=persisted.endZ,
                createdBy=persisted.createdBy,
                createdByName=persisted.createdByName or persisted.createdBy,
                updatedBy=persisted.updatedBy or persisted.createdBy,
                updatedByName=persisted.updatedByName
                or persisted.updatedBy
                or persisted.createdBy,
                createdAt=persisted.createdAt,
                updatedAt=persisted.updatedAt,
                version=persisted.version,
                capabilities=list(item_def.capabilities),
                useSound=item_def.use_sound,
                emitSound=item_def.emit_sound,
                params=deepcopy({**item_def.default_params, **persisted.params}),
                carrierId=persisted.carrierId,
                ruleState=deepcopy(persisted.ruleState or {}),
                protection=persisted.protection,
                sourceId=persisted.sourceId,
                quantity=persisted.quantity or 1,
                stackable=bool(persisted.stackable),
                occupiedOffsets=[
                    {"x": offset_x, "y": offset_y}
                    for offset_x, offset_y in item_def.occupied_offsets
                ],
            )
            handler = get_item_type_handler(item.type)
            if handler.hydrate is not None:
                handler.hydrate(
                    item, MappingProxyType(deepcopy(persisted.params)), self.geometry
                )
            if persisted.holderId:
                # Held by an account: it waits for that account, not in the world.
                item.carrierId = None
                if item.id in seen:
                    raise ValueError("Duplicate item id.")
                seen.add(item.id)
                stowed.setdefault(persisted.holderId, []).append(item)
                continue
            if handler.hydrate_placement is not None:
                handler.hydrate_placement(item, self.geometry)
            elif item.carrierId is not None:
                item.carrierId = None
                geometry = self.geometry or PlatformService(state_file=None)
                bounds = item_bounds(item)
                width, depth = bounds[3] - item.x + 1, bounds[4] - item.y + 1
                if not geometry.covers_rectangle(
                    item.x, item.y, bounds[3], bounds[4], item.z
                ):
                    for z in sorted(geometry.elevations):
                        position = geometry.find_placement(
                            width, depth, z, (item.x, item.y)
                        )
                        if position is not None:
                            move_item(item, *position, z)
                            break
                    else:
                        raise ValueError(
                            "Carried item has no supported resting placement."
                        )
            validate_item_bounds(item)
            if item.id in seen:
                raise ValueError("Duplicate item id.")
            seen.add(item.id)
            loaded[item.id] = item
        self.items = loaded
        self.stowed = stowed
        self.resting_positions = {
            item.id: (item.x, item.y, item.z) for item in loaded.values()
        }

    def dump_state(self) -> list[dict]:
        """Encode the durable item dataset shared by live saves and checkpoints."""

        live = [(item, self._holder(item)) for item in self.items.values()]
        offline = [
            (item, holder) for holder, held in self.stowed.items() for item in held
        ]
        return [
            PersistedWorldItem(
                id=item.id,
                type=item.type,
                title=item.title,
                x=item.x,
                y=item.y,
                z=item.z,
                endX=item.endX,
                endY=item.endY,
                endZ=item.endZ,
                createdBy=item.createdBy,
                createdByName=item.createdByName,
                updatedBy=item.updatedBy,
                updatedByName=item.updatedByName,
                createdAt=item.createdAt,
                updatedAt=item.updatedAt,
                version=item.version,
                params=item.params,
                carrierId=None if holder else item.carrierId,
                holderId=holder,
                ruleState=item.ruleState or None,
                protection=item.protection,
                sourceId=item.sourceId,
                quantity=item.quantity if item.quantity > 1 else None,
                stackable=item.stackable or None,
            ).model_dump(exclude_none=True)
            for item, holder in (*live, *offline)
        ] + [dict(record) for record in self.legacy_elevators]

    def _holder(self, item: WorldItem) -> str | None:
        """The account a carried item is saved under; None for an item in the world."""

        if not item.carrierId or self.carrier_account is None:
            return None
        return self.carrier_account(item.carrierId)

    def save_state(self) -> None:
        """Persist instance-only item data to configured state file."""

        if not self.state_file:
            return
        try:
            payload = self.dump_state()
            write_json_atomic(self.state_file, payload)
        except Exception as exc:
            LOGGER.warning(
                "failed to persist item state to %s: %s", self.state_file, exc
            )
