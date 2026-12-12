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
from .item_definitions import (
    ItemDefinition,
    bind,
    local_params,
    normalize_definition,
    validate_local_params,
)
from .item_geometry import (
    item_bounds,
    item_occupies_cell,
    move_item,
    validate_item_bounds,
)
from .protocol_models.items import PersistedWorldItem, WorldItem
from .item_type_handlers import get_item_type_handler
from .item_rules.model import active_item_references, validate_rules, validate_variables
from .platform_service import PlatformService
from .state_files import read_state_text, set_aside_unreadable, write_json_atomic

LOGGER = logging.getLogger("chgrid.server")


def _containment_error(
    item_id: str,
    parent_id: str | None,
    lookup: Callable[[str], WorldItem | PersistedWorldItem | None],
) -> str | None:
    seen = {item_id}
    while parent_id is not None:
        if parent_id in seen:
            return "Containing this item would create a cycle."
        seen.add(parent_id)
        parent = lookup(parent_id)
        if parent is None:
            return "The parent item no longer exists."
        parent_id = parent.parentItemId
    return None


class MissingItemTypeError(ValueError):
    """A saved item requires a package that is unavailable on this grid."""


def _unpack_item_state(raw: object) -> tuple[list, dict[str, ItemDefinition]]:
    if isinstance(raw, list):
        return raw, {}
    if (
        not isinstance(raw, dict)
        or set(raw) != {"items", "definitions"}
        or not isinstance(raw["items"], list)
        or not isinstance(raw["definitions"], list)
    ):
        raise ValueError(
            "Item state must contain an item list and optional definitions."
        )
    definitions: dict[str, ItemDefinition] = {}
    for entry in raw["definitions"]:
        definition = ItemDefinition.model_validate(entry)
        if definition.id in definitions:
            raise ValueError("Duplicate item definition id.")
        if not is_known_item_type(definition.type):
            raise MissingItemTypeError(
                f"Saved items require the missing item type '{definition.type}'."
            )
        definitions[definition.id] = definition
    return raw["items"], definitions


def _parse_entries(
    entries: list, definitions: dict[str, ItemDefinition]
) -> list[PersistedWorldItem]:
    records = []
    for entry in entries:
        definition_id = entry.get("definitionId") if isinstance(entry, dict) else None
        if definition_id is not None:
            definition = (
                definitions.get(definition_id)
                if isinstance(definition_id, str)
                else None
            )
            if definition is None:
                raise ValueError("Linked item refers to a missing definition.")
            record = PersistedWorldItem.model_validate(
                {
                    **entry,
                    "type": definition.type,
                    "title": definition.title,
                    "endX": None,
                    "endY": None,
                    "endZ": None,
                }
            )
            if any(
                not key or not target
                for key, target in (record.definitionRefs or {}).items()
            ):
                raise ValueError("Item definition references are invalid.")
        else:
            record = PersistedWorldItem.model_validate(entry)
            if "rules" in record.params or "ruleVariables" in record.params:
                params = deepcopy(record.params)
                params["rules"] = validate_rules(params.get("rules", []))
                params["ruleVariables"] = validate_variables(
                    params.get("ruleVariables", []), legacy=True
                )
                record = record.model_copy(update={"params": params})
        if not is_known_item_type(record.type):
            raise MissingItemTypeError(
                f"Saved items require the missing item type '{record.type}'."
            )
        records.append(record)
    return records


def parse_item_records(raw: object) -> list[PersistedWorldItem]:
    """Decode saved identities and check that their required item types are installed."""
    return _parse_entries(*_unpack_item_state(raw))


class _RuleReferenceIndex:
    """Count items with an authored reference to each exact target identity."""

    def __init__(self) -> None:
        self._targets: dict[str, set[str]] = {}
        self._incoming: dict[str, int] = {}

    def update(self, item: WorldItem, definition: ItemDefinition | None) -> None:
        if definition is None:
            targets = active_item_references(item)
        else:
            targets = {
                item.definitionRefs.get(target, target)
                for target in definition.item_references
            }
        self._replace(item.id, targets)

    def remove(self, item_id: str) -> None:
        self._replace(item_id, set())

    def has_target(self, item_id: str) -> bool:
        return item_id in self._incoming

    def _replace(self, item_id: str, targets: set[str]) -> None:
        previous = self._targets.pop(item_id, set())
        for target in previous - targets:
            remaining = self._incoming[target] - 1
            if remaining:
                self._incoming[target] = remaining
            else:
                del self._incoming[target]
        for target in targets - previous:
            self._incoming[target] = self._incoming.get(target, 0) + 1
        if targets:
            self._targets[item_id] = targets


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
        self.contained: dict[str, WorldItem] = {}
        self.definitions: dict[str, ItemDefinition] = {}
        self.definition_members: dict[str, dict[str, WorldItem]] = {}
        self._rule_references = _RuleReferenceIndex()
        self.resting_positions: dict[str, tuple[int, int, int]] = {}
        # Items held by accounts that are not connected, out of the live world.
        self.stowed: dict[str, list[WorldItem]] = {}
        # The account behind a live carrier id, while that carrier is connected.
        self.carrier_account: Callable[[str], str | None] | None = None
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
        """Insert or relocate an item after validating its containment location."""

        if item.parentItemId is not None and item.carrierId is not None:
            raise ValueError("An item cannot be both carried and contained.")
        if error := self.containment_error(item.id, item.parentItemId):
            raise ValueError(error)
        resting = self.resting_positions.get(item.id)
        # Account-held items return through unstow_items. New live identities and
        # live/contained relocations need no scan of every offline inventory.
        self._discard_item(item.id, include_stowed=False, prune=False)
        target = self.contained if item.parentItemId is not None else self.items
        target[item.id] = item
        if item.parentItemId is None and not item.carrierId:
            self.resting_positions[item.id] = (item.x, item.y, item.z)
        elif item.parentItemId is None and resting is not None:
            self.resting_positions[item.id] = resting
        if item.definitionId:
            self.definition_members.setdefault(item.definitionId, {})[item.id] = item
        self.refresh_rule_references(item)

    def remove_item(self, item_id: str, *, prune: bool = True) -> None:
        """Remove an item from any location, refusing to orphan its contents."""

        if self.children(item_id):
            raise ValueError("Empty the item's contents before deleting it.")
        self._discard_item(item_id, prune=prune)
        self._rule_references.remove(item_id)

    def _discard_item(
        self, item_id: str, *, include_stowed: bool = True, prune: bool = True
    ) -> None:
        item = (
            self.find_item(item_id)
            if include_stowed
            else self.items.get(item_id) or self.contained.get(item_id)
        )
        definition_id = item.definitionId if item is not None else None
        if definition_id:
            members = self.definition_members.get(definition_id)
            if members is not None:
                members.pop(item_id, None)
                if not members:
                    self.definition_members.pop(definition_id, None)
        self.items.pop(item_id, None)
        self.contained.pop(item_id, None)
        if include_stowed:
            for holder, held in tuple(self.stowed.items()):
                remaining = [item for item in held if item.id != item_id]
                if remaining:
                    self.stowed[holder] = remaining
                else:
                    del self.stowed[holder]
        self.resting_positions.pop(item_id, None)
        if prune and definition_id:
            self.prune_definition(definition_id)

    def attach_definition(
        self,
        item: WorldItem,
        definition: ItemDefinition,
        *,
        local: dict | None = None,
    ) -> None:
        """Bind an item to an authored definition and index its live identity."""
        previous = item.definitionId
        bind(item, definition, local=local)
        if previous and previous != definition.id:
            members = self.definition_members.get(previous)
            if members is not None:
                members.pop(item.id, None)
                if not members:
                    self.definition_members.pop(previous, None)
        self.definitions[definition.id] = definition
        if self.find_item(item.id) is item:
            self.definition_members.setdefault(definition.id, {})[item.id] = item
            self.refresh_rule_references(item)
        if previous and previous != definition.id:
            self.prune_definition(previous)

    def detach_definition(self, item: WorldItem) -> None:
        """Materialize a linked item as an independent snapshot."""
        definition_id = item.definitionId
        if not definition_id:
            return
        members = self.definition_members.get(definition_id)
        if members is not None:
            members.pop(item.id, None)
            if not members:
                self.definition_members.pop(definition_id, None)
        item.params = deepcopy(item.params)
        item.definitionId = None
        item.definitionRevision = 0
        item.copyMode = "independent"
        item.definitionRefs = {}
        self.prune_definition(definition_id)

    def prune_definitions(self) -> None:
        """Discard authored definitions with no current item references."""
        for definition_id in tuple(self.definitions):
            self.prune_definition(definition_id)

    def prune_definition(self, definition_id: str) -> None:
        """Discard one unreferenced authored definition in constant time."""
        if not self.definition_members.get(definition_id):
            self.definitions.pop(definition_id, None)
            self.definition_members.pop(definition_id, None)

    def refresh_rule_references(self, item: WorldItem) -> None:
        """Update the index after authoring or binding an existing item's rules."""
        self._rule_references.update(
            item, self.definitions.get(item.definitionId or "")
        )

    def has_active_reference_to(self, item_id: str) -> bool:
        """Whether a rule on any live, contained or offline item names this identity."""
        return self._rule_references.has_target(item_id)

    def children(self, parent_id: str) -> list[WorldItem]:
        """Return direct contents, preserving their insertion order."""
        return [
            item for item in self.contained.values() if item.parentItemId == parent_id
        ]

    def containment_error(self, item_id: str, parent_id: str | None) -> str | None:
        """Explain a missing parent or cycle before changing an item's location."""
        return _containment_error(item_id, parent_id, self.find_item)

    def root_item(self, item_id: str) -> WorldItem | None:
        """Resolve the live or offline root containing an item, including itself."""
        item = self.find_item(item_id)
        seen: set[str] = set()
        while item is not None and item.parentItemId is not None:
            if item.id in seen:
                return None
            seen.add(item.id)
            item = self.find_item(item.parentItemId)
        return item

    def all_items(self) -> Iterator[WorldItem]:
        """Every item that exists, including contained and offline-held items."""

        yield from self.items.values()
        yield from self.contained.values()
        for held in self.stowed.values():
            yield from held

    def find_item(self, item_id: str) -> WorldItem | None:
        """Return an item in any location, or None once it is gone."""

        return (
            self.items.get(item_id)
            or self.contained.get(item_id)
            or next(
                (
                    item
                    for held in self.stowed.values()
                    for item in held
                    if item.id == item_id
                ),
                None,
            )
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
            self.stow(client.user_id or client.id, item)
        return held

    def unstow_items(self, client: ClientConnection) -> list[WorldItem]:
        """Put an arriving account's stowed items back in its hands."""

        held = self.stowed.pop(client.user_id or "", [])
        for item in held:
            self.carry(item, client)
        return held

    def stow(self, holder: str, item: WorldItem) -> None:
        """Keep a root item, outside the world, for an account until it logs in."""

        item.carrierId = None
        self.stowed.setdefault(holder, []).append(item)

    def stowed_item(self, holder: str, item_id: str) -> WorldItem | None:
        """Return one root item an account holds offline, or None."""

        return next(
            (item for item in self.stowed.get(holder, ()) if item.id == item_id), None
        )

    def take_stowed(self, holder: str, item: WorldItem) -> None:
        """Remove one root item from an account's offline inventory."""

        held = self.stowed[holder]
        held.remove(item)
        if not held:
            del self.stowed[holder]

    def carry(self, item: WorldItem, client: ClientConnection) -> None:
        """Put a root item that is outside the world into a connected client's hands."""

        item.carrierId = client.id
        move_item(item, client.x, client.y, client.z)
        self.items[item.id] = item

    def place_stowed(
        self, holder: str, item: WorldItem, position: tuple[int, int, int]
    ) -> None:
        """Move an offline item to a checked position on the grid."""

        self.take_stowed(holder, item)
        move_item(item, *position)
        self.items[item.id] = item
        self.resting_positions[item.id] = position

    def resting_place(
        self,
        item: WorldItem,
        preferred: tuple[int, int, int],
        fits: Callable[[WorldItem], bool] | None = None,
    ) -> tuple[int, int, int] | None:
        """Try the preferred square, then fitting platforms from the lowest floor up."""

        geometry = self.geometry or PlatformService(state_file=None)
        bounds = item_bounds(item)
        width, depth = bounds[3] - item.x + 1, bounds[4] - item.y + 1
        x, y, z = preferred
        candidate = item.model_copy()
        if geometry.covers_rectangle(x, y, x + width - 1, y + depth - 1, z):
            move_item(candidate, *preferred)
            if fits is None or fits(candidate):
                return preferred
        for elevation in sorted(geometry.elevations):
            position = geometry.find_placement(width, depth, elevation, (x, y))
            if position is not None:
                move_item(candidate, *position, elevation)
                if fits is None or fits(candidate):
                    return (*position, elevation)
        return None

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

        entries, definitions = _unpack_item_state(raw)
        members_by_definition: dict[str, dict[str, WorldItem]] = {}
        rule_references = _RuleReferenceIndex()
        loaded: dict[str, WorldItem] = {}
        contained: dict[str, WorldItem] = {}
        stowed: dict[str, list[WorldItem]] = {}
        records = _parse_entries(entries, definitions)
        by_id = {record.id: record for record in records}
        if len(by_id) != len(records):
            raise ValueError("Duplicate item id.")
        for record in records:
            if (
                sum(
                    value is not None
                    for value in (
                        record.parentItemId,
                        record.holderId,
                        record.carrierId,
                    )
                )
                > 1
            ):
                raise ValueError("An item has conflicting locations.")
            if error := _containment_error(record.id, record.parentItemId, by_id.get):
                raise ValueError(error)
        for persisted in records:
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
                params=(
                    {}
                    if persisted.definitionId
                    else deepcopy({**item_def.default_params, **persisted.params})
                ),
                carrierId=persisted.carrierId,
                parentItemId=persisted.parentItemId,
                stock=persisted.stock,
                ruleState=deepcopy(persisted.ruleState or {}),
                protection=persisted.protection,
                sourceId=persisted.sourceId,
                copyAuthority=persisted.copyAuthority,
                copyMode=persisted.copyMode or "default",
                definitionRefs=persisted.definitionRefs or {},
                quantity=persisted.quantity or 1,
                stackable=bool(persisted.stackable),
                occupiedOffsets=[
                    {"x": offset_x, "y": offset_y}
                    for offset_x, offset_y in item_def.occupied_offsets
                ],
            )
            handler = get_item_type_handler(item.type)
            if definition_id := persisted.definitionId:
                definition = definitions[definition_id]
                if definition_id not in members_by_definition:
                    definition = normalize_definition(item, definition)
                    definitions[definition_id] = definition
                bind(
                    item,
                    definition,
                    local=validate_local_params(item, definition, persisted.params),
                )
                members_by_definition.setdefault(definition_id, {})[item.id] = item
                validate_item_bounds(item, stowed=bool(persisted.holderId))
            elif handler.hydrate is not None:
                handler.hydrate(
                    item, MappingProxyType(deepcopy(persisted.params)), self.geometry
                )
            rule_references.update(item, definitions.get(item.definitionId or ""))
            if item.parentItemId is not None:
                contained[item.id] = item
                continue
            if persisted.holderId:
                # Held by an account: it waits for that account, not in the world.
                item.carrierId = None
                stowed.setdefault(persisted.holderId, []).append(item)
                continue
            if handler.hydrate_placement is not None:
                handler.hydrate_placement(item, self.geometry)
            elif item.carrierId is not None:
                item.carrierId = None
                position = self.resting_place(item, (item.x, item.y, item.z))
                if position is None:
                    raise ValueError("Carried item has no supported resting placement.")
                move_item(item, *position)
            validate_item_bounds(item)
            loaded[item.id] = item
        self.items = loaded
        self.contained = contained
        self.stowed = stowed
        self.definitions = {
            definition_id: definitions[definition_id]
            for definition_id in members_by_definition
        }
        self.definition_members = members_by_definition
        self._rule_references = rule_references
        self.resting_positions = {
            item.id: (item.x, item.y, item.z) for item in loaded.values()
        }

    def dump_state(self) -> list[dict] | dict[str, list[dict]]:
        """Encode the durable item dataset shared by live saves and checkpoints."""

        records = [
            self._saved_record(item, self._holder(item)) for item in self.items.values()
        ]
        records.extend(
            self._saved_record(item, None) for item in self.contained.values()
        )
        records.extend(
            self._saved_record(item, holder)
            for holder, held in self.stowed.items()
            for item in held
        )
        if not self.definitions:
            return records
        return {
            "items": records,
            "definitions": [
                entry.model_dump(mode="json") for entry in self.definitions.values()
            ],
        }

    def _saved_record(self, item: WorldItem, holder: str | None) -> dict:
        definition = self.definitions[item.definitionId] if item.definitionId else None
        record = PersistedWorldItem(
            id=item.id,
            type=item.type,
            title=item.title,
            x=item.x,
            y=item.y,
            z=item.z,
            endX=item.endX if definition is None else None,
            endY=item.endY if definition is None else None,
            endZ=item.endZ if definition is None else None,
            createdBy=item.createdBy,
            createdByName=item.createdByName,
            updatedBy=item.updatedBy,
            updatedByName=item.updatedByName,
            createdAt=item.createdAt,
            updatedAt=item.updatedAt,
            version=item.version,
            params=local_params(item, definition) if definition else item.params,
            carrierId=None if holder else item.carrierId,
            holderId=holder,
            parentItemId=item.parentItemId,
            stock=item.stock,
            ruleState=item.ruleState or None,
            protection=item.protection,
            sourceId=item.sourceId,
            copyAuthority=item.copyAuthority,
            definitionId=item.definitionId,
            copyMode=item.copyMode if item.copyMode != "default" else None,
            definitionRefs=item.definitionRefs or None,
            quantity=item.quantity if item.quantity > 1 else None,
            stackable=item.stackable or None,
        ).model_dump(exclude_none=True)
        if definition is not None:
            del record["type"], record["title"]
        return record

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
