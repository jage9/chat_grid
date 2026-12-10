"""Planned, all-or-nothing inventory changes for Create item, Consume item and Exchange.

A plan is built against the world as it is and changes nothing: it lists new
items, quantity changes and whole removals, and remembers each touched item's
carrier and quantity. Planners read the world *as the plan would leave it*, so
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
from copy import deepcopy
from dataclasses import dataclass, field
from typing import TYPE_CHECKING, Any

from .client import ClientConnection
from .item_geometry import END_COORDINATES, move_item
from .item_protection import locked
from .item_rules.model import PRESET_AUTHOR
from .item_rules.holdings import MAX_BATCH, matches
import uuid

from .item_stacks import stack_for, type_stacks
from .item_type_handlers import get_item_type_handler
from .protocol_models.items import ItemRemovePacket, WorldItem

if TYPE_CHECKING:
    from .item_runtime import ItemRuntime

LOGGER = logging.getLogger("chgrid.server")

# Passed as prepare_copy's rule_author to keep each rule's own author.
KEEP_RULE_AUTHORS = "<keep rule authors>"
STALE = "Something changed while this was being prepared. Please try again."


@dataclass
class InventoryPlan:
    """What one operation will change, recorded without changing anything."""

    added: list[WorldItem] = field(default_factory=list)
    # Existing item id -> change in quantity.
    changes: dict[str, int] = field(default_factory=dict)
    removed: list[str] = field(default_factory=list)
    # Existing item id -> (carrier, quantity) when planned, re-checked on commit.
    seen: dict[str, tuple[str | None, int]] = field(default_factory=dict)
    # What to tell the person once the plan is committed.
    notes: list[str] = field(default_factory=list)

    def touch(self, item: WorldItem) -> None:
        """Remember an existing item's state before the plan changes it."""
        self.seen.setdefault(item.id, (item.carrierId, item.quantity))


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

    def prepare_copy(
        self,
        source: WorldItem,
        owner: ClientConnection,
        position: tuple[int, int, int],
        *,
        rule_author: str | None,
        carried: bool = False,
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
        item.protection = source.protection
        item.stackable = source.stackable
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
        elif not runtime._item_footprint_in_bounds(item):
            raise ValueError("The item footprint does not fit at this position.")
        return item, rules_dropped

    # Planners. Each returns why nothing can be done, or None after adding to the plan.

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
        and record their source.
        """
        runtime = self.runtime
        source = runtime.item_service.find_item(source_id)
        if source is None:
            return f"the {noun} no longer exists."
        if not recipient.user_id:
            return "only signed-in players can receive items."
        if author_id == PRESET_AUTHOR or not runtime.account_may(
            author_id, "item.create"
        ):
            return "the rule's author may not create items."
        administrator = runtime.account_may(author_id, "item.edit.any")
        if source.createdBy != author_id and not administrator:
            return f"the rule's author does not own the {noun}."
        if locked(source, "duplicate", author_id, administrator):
            return f"the {noun} is protected from duplication."
        here = (recipient.x, recipient.y, recipient.z)
        square = (
            (origin.x, origin.y, origin.z) if destination == "item_square" else here
        )
        received = f"{quantity} {source.title}" if quantity > 1 else source.title
        # A stackable source issues one stack, joining one the person holds if it can.
        stacked = source.stackable and type_stacks(source)
        try:
            probe = self.prepare_copy(
                source, recipient, here, rule_author=KEEP_RULE_AUTHORS, carried=True
            )[0]
            # The same capability pickup checks decides whether copies go to hands.
            to_hands = destination == "inventory" and "carryable" in probe.capabilities
            if stacked and to_hands:
                probe.sourceId = source.id
                stack = self.joinable(recipient, probe, quantity, plan)
                if stack is not None:
                    self._grow(plan, stack, quantity)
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
            if self.owned(recipient.user_id, plan) + objects > limit:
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
                self.prepare_copy(
                    source,
                    recipient,
                    here if index < held else square,
                    rule_author=KEEP_RULE_AUTHORS,
                    carried=index < held,
                )[0]
                for index in range(objects)
            ]
        except ValueError as exc:
            return str(exc).rstrip(".").lower() + "."
        for copy in copies:
            copy.sourceId = source.id
            copy.quantity = quantity if stacked else 1
        plan.added.extend(copies)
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
        eligible = [item for item in held if self.may_take(item, author_id)]
        have = sum(self.quantity(item, plan) for item in eligible)
        if have < quantity:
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
        return stack_for(
            item,
            self.carried(client, plan),
            count,
            lambda stack: self.quantity(stack, plan),
        )

    def plan_merge(
        self, plan: InventoryPlan, item: WorldItem, stack: WorldItem, count: int
    ) -> None:
        """Move `count` units of `item` into `stack`, retiring `item` if none are left."""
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

        The piece keeps the owner, source and protection, and counts as one more
        owned item, so the owner's limit applies; raises ValueError past it.
        """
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
                "version": 1,
                "createdAt": now,
                "updatedAt": now,
            },
        )
        move_item(piece, *position)
        self._grow(plan, item, -count)
        plan.added.append(piece)
        return piece

    def plan_remove(self, plan: InventoryPlan, item: WorldItem) -> None:
        """Remove an existing item whole, as Delete does."""
        plan.touch(item)
        plan.changes.pop(item.id, None)
        plan.removed.append(item.id)

    def _grow(self, plan: InventoryPlan, item: WorldItem, count: int) -> None:
        """Change an item's planned quantity, removing it when none are left."""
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

    async def apply(
        self, plan: InventoryPlan, notify: ClientConnection | None = None
    ) -> str | None:
        """Commit a plan whole, then clean up, save and publish; or change nothing.

        `notify` hears the plan's notes once it is committed. Returns why the
        plan could not be committed.
        """
        try:
            added, changed, removed = self._commit(plan)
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
            self._finish(removed, (*changed, *added), plan.notes, notify)
        )
        self._finishing.add(task)
        task.add_done_callback(self._finished)
        await asyncio.shield(task)
        return None

    async def _finish(
        self,
        removed: list[WorldItem],
        updated: tuple[WorldItem, ...],
        notes: list[str],
        notify: ClientConnection | None,
    ) -> None:
        """Clean up and publish a committed plan.

        Other handlers run during these awaits, so each upsert sends the item's
        current state, and an item removed meanwhile is not published again.
        """
        runtime = self.runtime
        for item in removed:
            await runtime.release_resources(item)
            await runtime.rules.item_removed(item)
            await runtime.delivery.broadcast(
                ItemRemovePacket(type="item_remove", itemId=item.id)
            )
        for item in updated:
            await runtime.broadcast_item(item)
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
    ) -> tuple[list[WorldItem], list[WorldItem], list[WorldItem]]:
        """Re-check, stage and apply a plan with no await, the commit boundary."""
        for item_id, (carrier, quantity) in plan.seen.items():
            item = self.items.get(item_id)
            if item is None or (item.carrierId, item.quantity) != (carrier, quantity):
                raise ValueError(STALE)
        staged: list[WorldItem] = []
        for item in plan.added:
            commit = self.runtime._hooks(item.type).commit_duplicate
            try:
                if commit is not None:
                    commit(item)
            except ValueError as exc:
                raise _StagingFailed(str(exc), staged) from exc
            staged.append(item)
        now = self.runtime.item_service.now_ms()
        changed = []
        for item_id, count in plan.changes.items():
            item = self.items[item_id]
            item.quantity += count
            item.updatedAt = now
            changed.append(item)
        removed = [self.items[item_id] for item_id in plan.removed]
        for item in removed:
            self.runtime.forget_item(item)
        for item in plan.added:
            self.runtime.item_service.add_item(item)
        return plan.added, changed, removed
