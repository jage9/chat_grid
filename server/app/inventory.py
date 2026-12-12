"""Planned, all-or-nothing inventory changes for Create item, Consume item and Exchange.

A plan is built against the world as it is and changes nothing: it lists new
items, quantity and stock changes and whole removals, and remembers each touched
item's revision and location. Planners read the world *as the plan would leave it*, so
one plan can take a payment and then deliver into the slot it frees.

`apply` commits a plan in one synchronous step. The grid's handlers share one
event loop, so a step with no await between re-checking the snapshot and the
last change is the commit boundary: no other handler can see half of a plan or
spend the same units. Package resources for new copies, such as a piano's
recording, are staged first and released again when any copy fails, before
anything in the world has changed. Cleanup hooks, saving and publication follow
the commit.
"""

from __future__ import annotations

import asyncio
import logging
from collections.abc import Callable
from copy import deepcopy
from dataclasses import dataclass, field
from typing import TYPE_CHECKING, Any

from .acoustic_zones import client_acoustic_zone_id
from .client import ClientConnection
from .item_geometry import END_COORDINATES, move_item
from .item_protection import REFUSALS, locked
from .item_definitions import ItemDefinition, bind, instance_params, local_params
from .item_rules.model import PRESET_AUTHOR, remap_item_references
from .item_rules.holdings import MAX_BATCH, matches
import uuid

from .item_stacks import stack_for, type_stacks
from .item_type_handlers import get_item_type_handler
from .protocol_models.audio import WorldSoundPacket
from .protocol_models.items import ItemCopyAuthority, ItemRemovePacket, WorldItem

if TYPE_CHECKING:
    from .item_runtime import ItemRuntime

LOGGER = logging.getLogger("chgrid.server")

# Passed as plan_copy's rule_author to keep each rule's own author.
KEEP_RULE_AUTHORS = "<keep rule authors>"
STALE = "Something changed while this was being prepared. Please try again."


@dataclass
class InventoryPlan:
    """What one operation will change, recorded without changing anything."""

    added: list[WorldItem] = field(default_factory=list)
    # Existing item id -> change in quantity.
    changes: dict[str, int] = field(default_factory=dict)
    removed: list[str] = field(default_factory=list)
    # Existing item id -> authored revision, location, quantity and stock at planning.
    seen: dict[str, tuple[Any, ...]] = field(default_factory=dict)
    stock_changes: dict[str, int] = field(default_factory=dict)
    moves: dict[str, tuple[str | None, str | None, tuple[int, int, int]]] = field(
        default_factory=dict
    )
    authored: set[str] = field(default_factory=set)
    checks: list[Callable[[], str | None]] = field(default_factory=list)
    # What to tell the person once the plan is committed.
    notes: list[str] = field(default_factory=list)
    # One cue per committed acquisition, including batches.
    acquisition_recipient: ClientConnection | None = None
    # Definitions first created by linked copies are installed only at commit.
    staged_definitions: dict[str, ItemDefinition] = field(default_factory=dict)
    # Reuse one staged definition for repeated issuance from the same source.
    source_definitions: dict[str, ItemDefinition] = field(default_factory=dict)
    # A default-mode source joins the shared definition with its first linked copy.
    source_bindings: dict[str, tuple[WorldItem, ItemDefinition, dict]] = field(
        default_factory=dict
    )

    def touch(self, item: WorldItem) -> None:
        """Remember an existing item's state before the plan changes it."""
        self.seen.setdefault(item.id, self.snapshot(item))

    @staticmethod
    def snapshot(item: WorldItem) -> tuple[Any, ...]:
        """The identity's authored revision and location observed by a planner."""
        return (
            item.version,
            item.parentItemId,
            item.carrierId,
            item.quantity,
            item.x,
            item.y,
            item.z,
            item.stock,
            (item.copyAuthority.rootId, item.copyAuthority.authorId)
            if item.copyAuthority
            else None,
            item.definitionId,
            item.definitionRevision,
        )


class _StagingFailed(Exception):
    def __init__(self, message: str, staged: list[WorldItem]) -> None:
        super().__init__(message)
        self.staged = staged


class Inventory:
    """Plans and commits inventory changes for the item runtime."""

    def __init__(self, runtime: ItemRuntime) -> None:
        """Bind to the runtime whose items, hooks and publication it uses."""
        self.runtime = runtime
        # Post-commit cleanup and publication, which outlive a canceled caller.
        self._finishing: set[asyncio.Task[None]] = set()

    @property
    def items(self) -> dict[str, WorldItem]:
        """The live world items."""
        return self.runtime.item_service.items

    # The world as a plan would leave it.

    def quantity(self, item: WorldItem, plan: InventoryPlan) -> int:
        """An item's quantity after the plan."""
        return item.quantity + plan.changes.get(item.id, 0)

    def carried(self, client: ClientConnection, plan: InventoryPlan) -> list[WorldItem]:
        """What `client` would hold after the plan."""
        gone = set(plan.removed)
        held = [
            item
            for item in self.runtime.item_service.find_carried_items(client.id)
            if item.id not in gone
        ]
        return held + [item for item in plan.added if item.carrierId == client.id]

    def owned(self, user_id: str, plan: InventoryPlan) -> int:
        """How many items `user_id` would own after the plan."""
        gone = set(plan.removed)
        return sum(
            1
            for item in (*self.runtime.item_service.all_items(), *plan.added)
            if item.createdBy == user_id and item.id not in gone
        )

    # Building copies.

    def _prepare_copy(
        self,
        source: WorldItem,
        owner: ClientConnection,
        position: tuple[int, int, int],
        *,
        rule_author: str | None,
        carried: bool = False,
        contained: bool = False,
    ) -> tuple[WorldItem, bool]:
        """Build an independent copy of `source`, owned by `owner`, without saving it.

        The copy has a fresh identity and runtime state, the source's authored
        properties, footprint and protection. Rules a preset shipped are kept;
        others are re-authored by `rule_author`, or kept as they are when it is
        KEEP_RULE_AUTHORS, or dropped when it is None. Returns the copy and
        whether rules were dropped; raises ValueError when it can't be placed.
        """
        runtime = self.runtime
        item = runtime.item_service.default_item(owner, source.type)
        item.x, item.y, item.z = position
        item.title = source.title
        item.params = deepcopy(source.params)
        item.protection = deepcopy(source.protection)
        item.copyMode = source.copyMode
        item.stackable = source.stackable
        item.stock = source.stock
        if contained:
            item.quantity = source.quantity
        rules_dropped = False
        if item.params.get("rules") and rule_author != KEEP_RULE_AUTHORS:
            kept = []
            for rule in item.params["rules"]:
                if rule.get("authorId") == PRESET_AUTHOR:
                    kept.append(rule)
                elif rule_author is not None:
                    kept.append({**rule, "authorId": rule_author})
                else:
                    rules_dropped = True
            item.params["rules"] = kept
        for end, start, new in zip(
            END_COORDINATES, (source.x, source.y, source.z), position
        ):
            endpoint = getattr(source, end)
            if endpoint is not None:
                setattr(item, end, endpoint + new - start)
        hooks = runtime._hooks(item.type)
        if hooks.prepare_duplicate is not None:
            hooks.prepare_duplicate(owner, item)
        item.params = get_item_type_handler(item.type).validate_update(
            item, deepcopy(item.params)
        )
        if carried:
            item.carrierId = owner.id
        elif not contained and not runtime._item_footprint_in_bounds(item):
            raise ValueError("The item footprint does not fit at this position.")
        return item, rules_dropped

    def linked_duplicate_error(self, source: WorldItem, author_id: str) -> str | None:
        """Whether `author_id` may create an instance sharing this definition."""
        administrator = self.runtime.account_may(author_id, "item.edit.any")
        may_author = self.runtime.account_may(author_id, "item.rules")
        for node in self._copy_sources(source):
            if not administrator and self._definition_owner(node) != author_id:
                return "Only the definition's owner may make linked copies."
            for rule in node.params.get("rules", []):
                rule_author = rule.get("authorId")
                if rule_author == PRESET_AUTHOR:
                    continue
                if not may_author:
                    return "Not authorized to share authored item rules."
                if not administrator and rule_author != author_id:
                    return "Only a rule's author or an item administrator may share it."
        return None

    def _definition_owner(self, source: WorldItem) -> str:
        if source.definitionId is not None:
            return self.runtime.item_service.definitions[source.definitionId].ownerId
        grant = source.copyAuthority
        if grant is not None and self.issued_copy_allows_source(
            source, source, grant.authorId
        ):
            return grant.authorId
        return source.createdBy

    def _definition_for(self, plan: InventoryPlan, source: WorldItem) -> ItemDefinition:
        """Return a live or lazily staged definition for one copy source."""
        if source.id in plan.source_definitions:
            return plan.source_definitions[source.id]
        service = self.runtime.item_service
        definition = (
            service.definitions.get(source.definitionId)
            if source.definitionId is not None
            else None
        )
        if definition is None:
            definition = ItemDefinition.from_item(source).model_copy(
                update={"ownerId": self._definition_owner(source)}
            )
            plan.staged_definitions[definition.id] = definition
            plan.source_bindings[source.id] = (
                source,
                definition,
                local_params(source, definition),
            )
        plan.source_definitions[source.id] = definition
        return definition

    def _copy_sources(self, source: WorldItem) -> list[WorldItem]:
        """Read a contained subtree in parent-first order, rejecting broken cycles."""
        service = self.runtime.item_service
        if not service.children(source.id):
            return [source]
        children: dict[str | None, list[WorldItem]] = {}
        for item in service.contained.values():
            children.setdefault(item.parentItemId, []).append(item)
        pending = [source]
        sources = []
        seen: set[str] = set()
        while pending:
            item = pending.pop()
            if item.id in seen:
                raise ValueError("An item's contents cannot contain an ancestor.")
            seen.add(item.id)
            sources.append(item)
            pending.extend(reversed(children.get(item.id, [])))
        return sources

    def issued_copy_allows_source(
        self,
        item: WorldItem,
        origin: WorldItem | None,
        author_id: str,
    ) -> bool:
        """Require both nodes to remain in the same currently owned issued scope."""
        grant = item.copyAuthority
        if (
            grant is None
            or origin is None
            or grant.authorId != author_id
            or origin.copyAuthority is None
            or origin.copyAuthority.rootId != grant.rootId
            or origin.createdBy != item.createdBy
        ):
            return False
        for node in (item, origin):
            seen: set[str] = set()
            while node.id != grant.rootId:
                if node.id in seen or node.parentItemId is None:
                    return False
                seen.add(node.id)
                parent = self.runtime.item_service.find_item(node.parentItemId)
                if parent is None:
                    return False
                node = parent
            if node.createdBy != item.createdBy:
                return False
        return True

    def copy_error(
        self,
        source: WorldItem,
        author_id: str,
        *,
        require_ownership: bool = False,
        origin: WorldItem | None = None,
    ) -> str | None:
        """Check copy authority for a public root and every private contained child."""
        runtime = self.runtime
        if runtime.item_service.find_item(source.id) is not source:
            return "The source item is no longer available."
        if not author_id or not runtime.account_may(author_id, "item.create"):
            return "Not authorized to create items."
        administrator = runtime.account_may(author_id, "item.edit.any")
        for current in self._copy_sources(source):
            if (
                (require_ownership or current is not source)
                and current.createdBy != author_id
                and not administrator
                and not (
                    require_ownership
                    and self.issued_copy_allows_source(current, origin, author_id)
                )
            ):
                return f"You do not own contained item {current.title}."
            if locked(current, "duplicate", author_id, administrator):
                return (
                    REFUSALS["duplicate"]
                    if current is source
                    else f"Contained item {current.title} is protected from duplication."
                )
        return None

    def plan_copy(
        self,
        plan: InventoryPlan,
        source: WorldItem,
        owner: ClientConnection,
        position: tuple[int, int, int],
        *,
        rule_author: str | None,
        carried: bool = False,
        author_id: str | None = None,
        require_ownership: bool = False,
        issued: bool = False,
        origin: WorldItem | None = None,
        linked: bool = False,
    ) -> tuple[WorldItem, bool]:
        """Plan a copied subtree with fresh identities and internal references.

        Descendants keep authored quantities and stock. Ordinary Duplicate gives
        copies no issuance provenance. Genuine issued copies record each node's
        original identity, while the issued root starts with unlimited stock.
        `linked` binds copied nodes to shared definitions instead of snapshotting
        their authored properties independently.
        """
        author = author_id or owner.user_id or owner.id
        if error := self.copy_error(
            source, author, require_ownership=require_ownership, origin=origin
        ):
            raise ValueError(error)
        if linked and not issued:
            if error := self.linked_duplicate_error(source, author):
                raise ValueError(error)
            plan.checks.append(lambda: self.linked_duplicate_error(source, author))
        sources = self._copy_sources(source)
        limit = self.runtime.host.max_items_per_user
        if self.owned(owner.user_id or owner.id, plan) + len(sources) > limit:
            raise ValueError(
                f"The copy would exceed your ownership limit of {limit} items."
            )
        copied = []
        rules_dropped = False
        for original in sources:
            child = original is not source
            item, dropped = self._prepare_copy(
                original,
                owner,
                (original.x, original.y, original.z) if child else position,
                rule_author=rule_author,
                carried=carried and not child,
                contained=child,
            )
            if issued:
                item.sourceId = original.id
                if not child:
                    item.stock = None
            copied.append(item)
            rules_dropped = rules_dropped or dropped
        identifiers = {old.id: new.id for old, new in zip(sources, copied)}
        canonical_refs: dict[str, str] = dict(identifiers)
        for original in sources:
            for reference_id, target_id in original.definitionRefs.items():
                if target_id in identifiers:
                    canonical_refs[reference_id] = identifiers[target_id]
        for original, item in zip(sources, copied):
            if issued:
                authority = original.createdBy
                previous = original.copyAuthority
                if previous is not None and self.issued_copy_allows_source(
                    original, source, previous.authorId
                ):
                    authority = previous.authorId
                item.copyAuthority = ItemCopyAuthority(
                    rootId=copied[0].id, authorId=authority
                )
            if original is not source:
                parent_id = original.parentItemId
                if parent_id is None:
                    raise ValueError(STALE)
                item.parentItemId = identifiers[parent_id]
            if linked:
                definition = self._definition_for(plan, original)
                item.definitionRefs = canonical_refs
                bind(item, definition, local=instance_params(item))
            else:
                remap_item_references(item, identifiers)
            plan.touch(original)
        expected = tuple(item.id for item in sources)
        plan.checks.append(
            lambda: (
                STALE
                if tuple(item.id for item in self._copy_sources(source)) != expected
                else None
            )
        )
        plan.checks.append(
            lambda: self.copy_error(
                source, author, require_ownership=require_ownership, origin=origin
            )
        )
        plan.added.extend(copied)
        return copied[0], rules_dropped

    # Planners. Each returns why nothing can be done, or None after adding to the plan.

    def create_error(self, client: ClientConnection, parent: WorldItem) -> str | None:
        """Whether an author may add one new identity inside this current parent."""
        if error := self.runtime.contents_permission_error(
            client, parent
        ) or self.runtime.creation_error(client):
            return error
        if parent.quantity != 1:
            return "A container must be a single item before adding contents."
        return None

    def move_error(
        self,
        client: ClientConnection,
        item: WorldItem,
        parent: WorldItem | None = None,
        destination: str = "ground",
    ) -> str | None:
        """Validate the same containment transition for an offer and its commit."""
        runtime = self.runtime
        service = runtime.item_service
        if service.find_item(item.id) is not item:
            return "Item changed. Review and retry."
        if error := runtime.contents_permission_error(client, item):
            return error
        if item.carrierId and item.carrierId != client.id:
            return "The item is held by another player."
        if parent is not None:
            if service.find_item(parent.id) is not parent:
                return "Container changed. Review and retry."
            if error := runtime.contents_permission_error(client, parent):
                return error
            if parent.quantity != 1:
                return "A container must be a single item before adding contents."
            if item.parentItemId == parent.id:
                return "The item is already in this container."
            if item.carrierId and runtime._locked(client, item, "handDrop"):
                return "The item is protected from being put down."
            return service.containment_error(item.id, parent.id)
        if destination not in {"ground", "inventory"}:
            return "Choose ground or inventory."
        if destination == "inventory":
            if "carryable" not in item.capabilities:
                return "This item cannot be carried."
            if not runtime._can_pickup_drop_item(client, item):
                return "Not authorized to pick up this item."
            held = service.find_carried_items(client.id)
            if (
                sum(other.id != item.id for other in held)
                >= runtime.host.max_carried_items
            ):
                return f"You can carry at most {runtime.host.max_carried_items} items."
        else:
            if error := runtime._placement_error(client):
                return error
            probe = item.model_copy(deep=True)
            probe.parentItemId = None
            probe.carrierId = None
            move_item(probe, client.x, client.y, client.z)
            if not runtime._item_footprint_in_bounds(probe):
                return "The item footprint does not fit at this position."
        return None

    def plan_move(
        self,
        plan: InventoryPlan,
        client: ClientConnection,
        item: WorldItem,
        parent: WorldItem | None = None,
        destination: str = "ground",
    ) -> str | None:
        """Plan a whole-identity move, preserving its descendants and resources."""
        if error := self.move_error(client, item, parent, destination):
            return error
        plan.touch(item)
        if parent is not None:
            plan.touch(parent)
        plan.checks.append(lambda: self.move_error(client, item, parent, destination))
        position = (client.x, client.y, client.z)
        plan.checks.append(
            lambda: STALE if (client.x, client.y, client.z) != position else None
        )
        carrier_id = (
            client.id if parent is None and destination == "inventory" else None
        )
        plan.moves[item.id] = (
            parent.id if parent is not None else None,
            carrier_id,
            position,
        )
        if carrier_id is not None and item.carrierId != carrier_id:
            plan.acquisition_recipient = client
        return None

    async def move(
        self,
        client: ClientConnection,
        item: WorldItem,
        parent: WorldItem | None = None,
        destination: str = "ground",
    ) -> str | None:
        """Move an authored item whole through the shared inventory commit."""
        plan = InventoryPlan()
        return self.plan_move(
            plan, client, item, parent, destination
        ) or await self.apply(plan)

    def plan_create_contained(
        self,
        plan: InventoryPlan,
        client: ClientConnection,
        parent: WorldItem,
        item: WorldItem,
    ) -> str | None:
        """Plan one newly authored item inside a validated parent."""
        if error := self.create_error(client, parent):
            return error
        plan.touch(parent)
        plan.checks.append(lambda: self.create_error(client, parent))
        item.parentItemId = parent.id
        item.carrierId = None
        plan.added.append(item)
        plan.authored.add(item.id)
        return None

    async def create_contained(
        self,
        client: ClientConnection,
        parent: WorldItem,
        item_type: str,
        preset: str | None = None,
    ) -> str | None:
        """Create contained stock through the ordinary type's authored creation hooks."""
        if error := self.create_error(client, parent):
            return error
        try:
            item = self.runtime.prepare_authored_item(client, item_type, preset)
        except ValueError as exc:
            return str(exc)
        plan = InventoryPlan()
        return self.plan_create_contained(
            plan, client, parent, item
        ) or await self.apply(plan)

    def plan_issue(
        self,
        plan: InventoryPlan,
        source_id: str,
        recipient: ClientConnection,
        author_id: str,
        destination: str,
        quantity: int,
        origin: WorldItem,
        noun: str = "source item",
    ) -> str | None:
        """Plan new copies of a world item for `recipient`, as Create item issues them.

        `noun` names the source in refusals, such as "product" for Exchange.

        The rule's author must be allowed to create items and own the source,
        or administer items, and the source's duplicate lock must allow them.
        Carryable copies go to the recipient's hands while slots last, joining
        a stack they hold when they can; the rest, and anything that can't be
        carried, go to the recipient's square, or the item's square when
        chosen. The copies belong to the recipient, keep their rules' authors
        and record their source. Finite contained sources reserve the issued
        unit count, including merges and copies set down on the ground.
        """
        runtime = self.runtime
        source = runtime.item_service.find_item(source_id)
        if source is None:
            return f"the {noun} no longer exists."
        plan.touch(source)
        if not recipient.user_id:
            return "only signed-in players can receive items."
        if author_id == PRESET_AUTHOR or not runtime.account_may(
            author_id, "item.create"
        ):
            return "the rule's author may not create items."
        administrator = runtime.account_may(author_id, "item.edit.any")
        if (
            source.createdBy != author_id
            and not administrator
            and not self.issued_copy_allows_source(source, origin, author_id)
        ):
            return f"the rule's author does not own the {noun}."
        if locked(source, "duplicate", author_id, administrator):
            return f"the {noun} is protected from duplication."
        if error := self.copy_error(
            source, author_id, require_ownership=True, origin=origin
        ):
            return error
        plan.checks.append(
            lambda: self.copy_error(
                source, author_id, require_ownership=True, origin=origin
            )
        )
        if source.parentItemId is not None and source.stock is not None:
            available = source.stock + plan.stock_changes.get(source.id, 0)
            if quantity > available:
                return (
                    f"the {noun} has {available} in stock, but {quantity} are needed."
                )
        here = (recipient.x, recipient.y, recipient.z)
        square = (
            (origin.x, origin.y, origin.z) if destination == "item_square" else here
        )
        received = f"{quantity} {source.title}" if quantity > 1 else source.title
        # A stackable source issues one stack, joining one the person holds if it can.
        tree_size = len(self._copy_sources(source))
        stacked = tree_size == 1 and source.stackable and type_stacks(source)
        linked = source.copyMode == "linked" or (
            source.copyMode == "default" and stacked
        )
        try:
            probe = self._prepare_copy(
                source, recipient, here, rule_author=KEEP_RULE_AUTHORS, carried=True
            )[0]
            if linked:
                definition = self._definition_for(plan, source)
                probe.definitionRefs = {source.id: probe.id}
                probe.definitionRefs.update(
                    {
                        reference_id: (
                            probe.id if target_id == source.id else target_id
                        )
                        for reference_id, target_id in source.definitionRefs.items()
                    }
                )
                bind(probe, definition, local=instance_params(probe))
            previous = source.copyAuthority
            authority = source.createdBy
            if previous is not None and self.issued_copy_allows_source(
                source, source, previous.authorId
            ):
                authority = previous.authorId
            probe.copyAuthority = ItemCopyAuthority(rootId=probe.id, authorId=authority)
            # The same capability pickup checks decides whether copies go to hands.
            to_hands = destination == "inventory" and "carryable" in probe.capabilities
            if stacked and to_hands:
                probe.sourceId = source.id
                stack = self.joinable(recipient, probe, quantity, plan)
                if stack is not None:
                    self._grow(plan, stack, quantity)
                    self._reserve_stock(plan, source, quantity)
                    plan.acquisition_recipient = recipient
                    plan.notes.append(
                        f"You received {received}. "
                        f"You now have {self.quantity(stack, plan)}."
                    )
                    return None
            objects = 1 if stacked else quantity
            if objects > MAX_BATCH:
                return (
                    f"only a stackable {noun} can be given more than {MAX_BATCH} "
                    "at a time."
                )
            limit = runtime.host.max_items_per_user
            if self.owned(recipient.user_id, plan) + objects * tree_size > limit:
                return f"the recipient would own more than {limit} items."
            held = 0
            if to_hands:
                free = runtime.host.max_carried_items - len(
                    self.carried(recipient, plan)
                )
                held = max(0, min(objects, free))
            if (
                held < objects
                and destination != "item_square"
                and runtime.on_incline(recipient)
            ):
                return "there is no room to set items down on an incline."
            copies = [
                self.plan_copy(
                    plan,
                    source,
                    recipient,
                    here if index < held else square,
                    rule_author=KEEP_RULE_AUTHORS,
                    carried=index < held,
                    author_id=author_id,
                    require_ownership=True,
                    issued=True,
                    origin=origin,
                    linked=linked,
                )[0]
                for index in range(objects)
            ]
        except ValueError as exc:
            return str(exc).rstrip(".").lower() + "."
        for copy in copies:
            copy.sourceId = source.id
            copy.quantity = quantity if stacked else 1
        self._reserve_stock(plan, source, quantity)
        if held:
            plan.acquisition_recipient = recipient
        message = f"You received {received}."
        set_down = (quantity if held == 0 else 0) if stacked else objects - held
        if destination == "inventory" and set_down:
            one = set_down == 1
            if not to_hands:
                message += (
                    f" {'It' if one else 'They'} can't be carried, so "
                    f"{'it was' if one else 'they were'} set down at your feet."
                )
            else:
                message += (
                    f" Your hands are full, so {set_down} "
                    f"{'was' if one else 'were'} set down at your feet."
                )
        plan.notes.append(message)
        return None

    @staticmethod
    def _reserve_stock(plan: InventoryPlan, source: WorldItem, quantity: int) -> None:
        """Reserve issued units without changing an unlimited or physical source."""
        if source.parentItemId is not None and source.stock is not None:
            plan.stock_changes[source.id] = (
                plan.stock_changes.get(source.id, 0) - quantity
            )

    def may_take(self, item: WorldItem, author_id: str) -> bool:
        """Whether a rule by `author_id` may take a held item.

        Administrators may take anything. Otherwise the author must be the
        item's protection authority, or, for an unprotected item, its owner or
        the owner of the source it was issued from.
        """
        if author_id == PRESET_AUTHOR or not author_id:
            return False
        if self.runtime.account_may(author_id, "item.edit.any"):
            return True
        if item.protection is not None:
            return item.protection.authorityId == author_id
        source = self.runtime.item_service.find_item(item.sourceId or "")
        return item.createdBy == author_id or (
            source is not None and source.createdBy == author_id
        )

    def plan_take(
        self,
        plan: InventoryPlan,
        actor: ClientConnection,
        author_id: str,
        args: dict[str, Any],
        quantity: int,
        *,
        note: bool = False,
    ) -> str | None:
        """Plan taking `quantity` matching units from what `actor` holds.

        Only units the rule may take count. Smaller stacks are used first and
        emptied items are removed. With `note`, the person is told what they paid.
        """
        held = [item for item in self.carried(actor, plan) if matches(item, args)]
        allowed = [item for item in held if self.may_take(item, author_id)]
        eligible = [
            item for item in allowed if not self.runtime.item_service.children(item.id)
        ]
        have = sum(self.quantity(item, plan) for item in eligible)
        if have < quantity:
            if len(eligible) != len(allowed):
                return "empty the item's contents before consuming it."
            if sum(self.quantity(item, plan) for item in held) > have:
                return f"this needs {quantity}, and {have} of yours can be used here."
            return f"this needs {quantity}, and you have {have}."
        remaining = quantity
        titles = set()
        for item in sorted(eligible, key=lambda i: self.quantity(i, plan)):
            take = min(self.quantity(item, plan), remaining)
            remaining -= take
            titles.add(item.title)
            self._grow(plan, item, -take)
            if not remaining:
                break
        if note:
            paid = titles.pop() if len(titles) == 1 else "items"
            plan.notes.append(f"You paid {quantity} {paid}.")
        return None

    def joinable(
        self,
        client: ClientConnection,
        item: WorldItem,
        count: int,
        plan: InventoryPlan,
    ) -> WorldItem | None:
        """A stack `client` would hold after the plan that `count` of `item` can join."""
        if self.runtime.item_service.children(item.id):
            return None
        stack = stack_for(
            item,
            [
                held
                for held in self.carried(client, plan)
                if not self.runtime.item_service.children(held.id)
            ],
            count,
            lambda stack: self.quantity(stack, plan),
        )
        if (
            stack is not None
            and self._retires_linked_identity(item, count, plan)
            and (self.runtime.item_service.has_active_reference_to(item.id))
        ):
            # Keep this exact identity alive while an authored rule names it.
            return None
        return stack

    def _retires_linked_identity(
        self, item: WorldItem, count: int, plan: InventoryPlan
    ) -> bool:
        return (
            item.definitionId is not None
            and self.quantity(item, plan) <= count
            and (
                item.id in self.items or item.id in self.runtime.item_service.contained
            )
        )

    def plan_merge(
        self, plan: InventoryPlan, item: WorldItem, stack: WorldItem, count: int
    ) -> None:
        """Move `count` units of `item` into `stack`, retiring `item` if none are left."""
        if self.runtime.item_service.children(
            item.id
        ) or self.runtime.item_service.children(stack.id):
            raise ValueError("Empty the item's contents before merging it.")
        if self._retires_linked_identity(item, count, plan):

            def reference_error() -> str | None:
                if self.runtime.item_service.has_active_reference_to(item.id):
                    return "An item used by an active rule cannot be merged away."
                return None

            if error := reference_error():
                raise ValueError(error)
            plan.checks.append(reference_error)
        self._grow(plan, item, -count)
        self._grow(plan, stack, count)

    def plan_split(
        self,
        plan: InventoryPlan,
        item: WorldItem,
        count: int,
        *,
        carrier: ClientConnection | None,
        position: tuple[int, int, int],
    ) -> WorldItem:
        """Take `count` units off a stack as a fresh item, held by `carrier` or on the ground.

        The piece keeps owner, provenance, protection and definition membership.
        Issuance stock stays with the original; copy authority follows its root scope.
        """
        if self.runtime.item_service.children(item.id):
            raise ValueError("Empty the item's contents before splitting it.")
        limit = self.runtime.host.max_items_per_user
        if self.owned(item.createdBy, plan) + 1 > limit:
            raise ValueError(
                f"Splitting this stack would pass its owner's limit of {limit} items."
            )
        now = self.runtime.item_service.now_ms()
        piece = item.model_copy(
            deep=True,
            update={
                "id": str(uuid.uuid4()),
                "quantity": count,
                "carrierId": carrier.id if carrier is not None else None,
                "parentItemId": None,
                "stock": None,
                "version": 1,
                "createdAt": now,
                "updatedAt": now,
            },
        )
        if item.definitionRefs:
            piece.definitionRefs = {
                reference_id: piece.id if target_id == item.id else target_id
                for reference_id, target_id in item.definitionRefs.items()
            }
        if piece.copyAuthority is not None and piece.copyAuthority.rootId == item.id:
            piece.copyAuthority.rootId = piece.id
        move_item(piece, *position)
        self._grow(plan, item, -count)
        plan.added.append(piece)
        return piece

    def plan_remove(self, plan: InventoryPlan, item: WorldItem) -> None:
        """Remove an existing item whole, as Delete does."""
        if self.runtime.item_service.children(item.id):
            raise ValueError("Empty the item's contents before deleting it.")
        plan.touch(item)
        plan.changes.pop(item.id, None)
        plan.removed.append(item.id)

    def _grow(self, plan: InventoryPlan, item: WorldItem, count: int) -> None:
        """Change an item's planned quantity, removing it when none are left."""
        if self.runtime.item_service.children(item.id):
            raise ValueError("Empty the item's contents before changing its quantity.")
        if item in plan.added:
            item.quantity += count
            if item.quantity <= 0:
                plan.added.remove(item)
            return
        plan.touch(item)
        plan.changes[item.id] = plan.changes.get(item.id, 0) + count
        if self.quantity(item, plan) <= 0:
            del plan.changes[item.id]
            plan.removed.append(item.id)

    # Commit.

    async def play_acquisition_sound(self, recipient: ClientConnection) -> None:
        """Emit the pickup cue from the recipient through the world sound pipeline."""
        x, y, z = self.runtime.host.incline_service.spatial_position(recipient)
        await self.runtime.delivery.broadcast(
            WorldSoundPacket(
                type="world_sound",
                sound="/sounds/item_pickup.ogg",
                x=x,
                y=y,
                z=z,
                acousticZoneId=client_acoustic_zone_id(recipient),
                actorId=recipient.id,
                localFeedback=True,
            ),
        )

    async def apply(
        self, plan: InventoryPlan, notify: ClientConnection | None = None
    ) -> str | None:
        """Commit a plan whole, then clean up, save and publish; or change nothing.

        `notify` hears the plan's notes once it is committed. Any acquisition
        cue originates at the recipient. Returns why the plan could not be committed.
        """
        try:
            added, changed, removed, moved = self._commit(plan)
        except _StagingFailed as failure:
            for item in failure.staged:
                await self.runtime.release_resources(item)
            return str(failure)
        except ValueError as exc:
            return str(exc)
        self.runtime.request_state_save()
        # Once committed, the change is finished even if the caller is canceled,
        # such as a rule whose own item this plan removed.
        task = asyncio.ensure_future(
            self._finish(
                removed,
                (*changed, *added),
                moved,
                plan.notes,
                notify,
                plan.acquisition_recipient,
            )
        )
        self._finishing.add(task)
        task.add_done_callback(self._finished)
        await asyncio.shield(task)
        return None

    async def _finish(
        self,
        removed: list[WorldItem],
        updated: tuple[WorldItem, ...],
        moved: list[tuple[WorldItem, bool]],
        notes: list[str],
        notify: ClientConnection | None,
        acquisition_recipient: ClientConnection | None,
    ) -> None:
        """Clean up and publish a committed plan.

        Other handlers run during these awaits, so each upsert sends the item's
        current state, and an item removed meanwhile is not published again.
        """
        runtime = self.runtime
        for item, was_live in moved:
            await runtime.containment_changed(item, was_live)
        for item in removed:
            await runtime.release_resources(item)
            await runtime.rules.item_removed(item)
            await runtime.delivery.broadcast(
                ItemRemovePacket(type="item_remove", itemId=item.id)
            )
        for item in updated:
            await runtime.broadcast_item(item)
        if acquisition_recipient is not None:
            await self.play_acquisition_sound(acquisition_recipient)
        if notify is not None:
            for note in notes:
                await runtime.send_text_to(notify, note)

    def _finished(self, task: asyncio.Task[None]) -> None:
        self._finishing.discard(task)
        if not task.cancelled() and (error := task.exception()) is not None:
            LOGGER.error("Inventory publication failed", exc_info=error)

    async def drain(self) -> None:
        """Let committed changes finish publishing, before a world restore replaces them."""
        while pending := tuple(self._finishing):
            await asyncio.gather(*pending, return_exceptions=True)
            # Done callbacks may not have run yet; never spin on finished tasks.
            self._finishing.difference_update(pending)

    def _commit(
        self, plan: InventoryPlan
    ) -> tuple[
        list[WorldItem], list[WorldItem], list[WorldItem], list[tuple[WorldItem, bool]]
    ]:
        """Re-check, stage and apply a plan with no await, the commit boundary."""
        service = self.runtime.item_service
        originals: dict[str, WorldItem] = {}
        for item_id in set(plan.moves) | set(plan.changes) | set(plan.removed):
            item = service.find_item(item_id)
            if item is None:
                raise ValueError(STALE)
            originals[item_id] = item
        for item_id, snapshot in plan.seen.items():
            item = service.find_item(item_id)
            if item is None or InventoryPlan.snapshot(item) != snapshot:
                raise ValueError(STALE)
        for check in plan.checks:
            if error := check():
                raise ValueError(error)
        stocked: list[tuple[WorldItem, int]] = []
        for item_id, count in plan.stock_changes.items():
            source = service.find_item(item_id)
            if (
                source is None
                or source.parentItemId is None
                or source.stock is None
                or count > 0
                or source.stock + count < 0
                or item_id in plan.removed
            ):
                raise ValueError(STALE)
            stocked.append((source, source.stock + count))
        for item_id in (*plan.changes, *plan.removed):
            if service.children(item_id):
                raise ValueError(
                    "Empty the item's contents before changing its quantity or deleting it."
                )
        if set(plan.moves).intersection((*plan.changes, *plan.removed)):
            raise ValueError(
                "An item cannot be moved and consumed by the same operation."
            )
        for owner in {item.createdBy for item in plan.added}:
            if self.owned(owner, plan) > self.runtime.host.max_items_per_user:
                raise ValueError(
                    "This would exceed the owner's maximum number of items."
                )
        proposed = {item.id: item for item in plan.added}
        for item_id, (parent_id, carrier_id, position) in plan.moves.items():
            proposed[item_id] = originals[item_id].model_copy(deep=True)
            proposed[item_id].parentItemId = parent_id
            proposed[item_id].carrierId = carrier_id
            if parent_id is None:
                move_item(proposed[item_id], *position)
        depths = {}
        for item in proposed.values():
            if item.parentItemId is not None and item.carrierId is not None:
                raise ValueError("An item cannot be both carried and contained.")
            current = item
            ancestors = {item.id}
            while current.parentItemId is not None:
                parent_id = current.parentItemId
                if parent_id in ancestors:
                    raise ValueError("An item's contents cannot contain an ancestor.")
                ancestors.add(parent_id)
                parent = proposed.get(parent_id) or service.find_item(parent_id)
                if parent is None or parent_id in plan.removed:
                    raise ValueError("The container no longer exists.")
                if self.quantity(parent, plan) != 1:
                    raise ValueError(
                        "A container must be a single item before adding contents."
                    )
                current = parent
            depths[item.id] = len(ancestors)
        staged: list[WorldItem] = []
        for item in plan.added:
            commit = self.runtime._hooks(item.type).commit_duplicate
            try:
                if commit is not None and item.id not in plan.authored:
                    commit(item)
            except ValueError as exc:
                raise _StagingFailed(str(exc), staged) from exc
            staged.append(item)
        now = self.runtime.item_service.now_ms()
        moved = []

        for item_id in sorted(plan.moves, key=lambda identifier: depths[identifier]):
            item = originals[item_id]
            was_live = item_id in self.items
            target = proposed[item_id]
            item.parentItemId = target.parentItemId
            item.carrierId = target.carrierId
            if target.parentItemId is None:
                move_item(item, target.x, target.y, target.z)
            item.updatedAt = now
            item.version += 1
            service.add_item(item)
            moved.append((item, was_live))
        changed = []
        for source, remaining in stocked:
            source.stock = remaining
            source.updatedAt = now
            source.version += 1
            changed.append(source)
        for item_id, count in plan.changes.items():
            item = originals[item_id]
            item.quantity += count
            item.updatedAt = now
            changed.append(item)
        removed = [originals[item_id] for item_id in plan.removed]
        removed_definition_ids = {
            item.definitionId for item in removed if item.definitionId is not None
        }
        for item in removed:
            self.runtime.forget_item(item, prune=False)
        service.definitions.update(plan.staged_definitions)
        for source, definition, local in plan.source_bindings.values():
            service.attach_definition(source, definition, local=local)
        for item in plan.added:
            self.runtime.item_service.add_item(item)
        for definition_id in removed_definition_ids:
            service.prune_definition(definition_id)
        versioned_ids = {source.id for source, _ in stocked} | set(plan.moves)
        for source, _, _ in plan.source_bindings.values():
            if source.id not in versioned_ids:
                source.updatedAt = now
                source.version += 1
                if all(item.id != source.id for item in changed):
                    changed.append(source)
        return plan.added, changed, removed, moved
