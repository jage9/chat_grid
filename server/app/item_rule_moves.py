"""Authorize rule-driven location changes and commit them through inventory plans."""

from __future__ import annotations

from dataclasses import dataclass
from typing import Any

from .client import ClientConnection
from .inventory import InventoryPlan
from .item_geometry import move_item
from .item_protection import locked
from .item_rules.model import PRESET_AUTHOR
from .item_rules.registry import RuleContext
from .item_rules.targets import item_reference, recipient
from .item_stacks import type_stacks
from .protocol_models.items import WorldItem


@dataclass(frozen=True)
class _Move:
    source: WorldItem
    parent: WorldItem | None
    receiver: ClientConnection | None
    position: tuple[int, int, int]
    count: int

    def destination(self) -> tuple[str | None, str | None, tuple[int, int, int]]:
        return (
            self.parent.id if self.parent else None,
            self.receiver.id if self.receiver else None,
            self.position,
        )


def _authority(ctx: RuleContext, item: WorldItem) -> None:
    runtime = ctx.engine.runtime
    author = str(ctx.rule.get("authorId", ""))
    if author == PRESET_AUTHOR:
        author = ctx.item.createdBy
    administrator = runtime.account_may(author, "item.edit.any")
    current = item
    while True:
        if locked(current, "edit", author, administrator) or not (
            administrator
            or current.createdBy == author
            and runtime.account_may(author, "item.edit.own")
        ):
            raise ValueError(
                "The rule's author cannot move this item or access its container."
            )
        if current.parentItemId is None:
            if runtime.items.get(current.id) is not current:
                raise ValueError("The item is not in the active world.")
            if current.carrierId and (
                ctx.actor is None or current.carrierId != ctx.actor.id
            ):
                raise ValueError("The item is held by another player.")
            return
        parent = runtime.item_service.find_item(current.parentItemId)
        if parent is None:
            raise ValueError("The enclosing container no longer exists.")
        current = parent


def _resolve(ctx: RuleContext, args: dict[str, Any]) -> _Move:
    runtime, actor = ctx.engine.runtime, ctx.actor
    if actor is not None and (
        not ctx.engine._live(actor) or actor.revoked or actor.session_replaced
    ):
        raise ValueError("The person has left.")
    if actor is not None and runtime.is_teleporting(actor):
        raise ValueError("The item is unavailable during teleport travel.")
    _authority(ctx, ctx.item)
    source_id = item_reference(ctx, args, "source")
    source = runtime.item_service.find_item(source_id or "")
    if source is None:
        raise ValueError("The source item is no longer available.")
    _authority(ctx, source)
    quantity = args.get("quantity", 0)
    if isinstance(quantity, bool) or not isinstance(quantity, int) or quantity < 0:
        raise ValueError(
            "Move needs a whole number of units, or zero for the whole item."
        )
    count = source.quantity if quantity == 0 else quantity
    if count > source.quantity:
        raise ValueError("The source no longer has that many units.")
    if count < source.quantity and not (source.stackable and type_stacks(source)):
        raise ValueError("Only stackable items can be moved in part.")
    if source.carrierId:
        if actor is None:
            raise ValueError("Moving a held item needs its holder.")
        if runtime._locked(
            actor, source, "handDrop"
        ) or not runtime._can_pickup_drop_item(actor, source):
            raise ValueError("The person cannot hand or put down this item.")
    destination = args["destination"]
    parent = None
    receiver = None
    position = (source.x, source.y, source.z)
    if destination == "container":
        target_id = item_reference(ctx, args, "target")
        parent = runtime.item_service.find_item(target_id or "")
        if parent is None:
            raise ValueError("The target container is no longer available.")
        _authority(ctx, parent)
        if parent.quantity != 1:
            raise ValueError("The target container must be a single item.")
        if error := runtime.item_service.containment_error(source.id, parent.id):
            raise ValueError(error)
    elif destination in {"actor_inventory", "selected_inventory"}:
        receiver = recipient(
            ctx, "selected" if destination == "selected_inventory" else "actor"
        )
        if (
            receiver is None
            or not ctx.engine._live(receiver)
            or not receiver.authenticated
            or not receiver.user_id
            or not receiver.world_ready
            or receiver.revoked
            or receiver.session_replaced
            or runtime.is_teleporting(receiver)
        ):
            raise ValueError("The recipient is no longer available.")
        if "carryable" not in source.capabilities or not runtime._can_pickup_drop_item(
            receiver, source
        ):
            raise ValueError("The recipient cannot carry this item.")
        held = runtime.item_service.find_carried_items(receiver.id)
        can_merge = (
            runtime.inventory.joinable(receiver, source, count, InventoryPlan())
            is not None
        )
        if (
            not can_merge
            and sum(item.id != source.id for item in held)
            >= runtime.host.max_carried_items
        ):
            raise ValueError("The recipient's inventory is full.")
        position = (receiver.x, receiver.y, receiver.z)
    elif destination in {"actor_square", "item_square"}:
        if destination == "actor_square":
            if actor is None:
                raise ValueError("This destination needs a person.")
            if runtime.on_incline(actor):
                raise ValueError("Step off the incline before setting items down.")
            position = (actor.x, actor.y, actor.z)
        else:
            position = (ctx.item.x, ctx.item.y, ctx.item.z)
        probe = source.model_copy(
            deep=True, update={"parentItemId": None, "carrierId": None}
        )
        move_item(probe, *position)
        if not runtime._item_footprint_in_bounds(probe):
            raise ValueError("The item footprint does not fit at this destination.")
    else:
        raise ValueError("That Move destination is unavailable.")
    return _Move(source, parent, receiver, position, count)


async def move_rule_item(ctx: RuleContext, args: dict[str, Any]) -> str | None:
    """Move existing units atomically, reporting a refusal to the triggering person.

    Whole moves retain their identity and resources unless they join an existing
    compatible inventory stack, which retains its receiving identity. Physical
    transition rules run once
    after success, and containment transitions have no pickup/drop/hand event.
    """
    runtime = ctx.engine.runtime
    try:
        move = _resolve(ctx, args)
        source = move.source
        before = (source.parentItemId, source.carrierId)
        if before == move.destination()[:2] and (
            move.parent
            or move.receiver
            or (source.x, source.y, source.z) == move.position
        ):
            return None
        plan = InventoryPlan()
        plan.touch(source)
        if move.parent is not None:
            plan.touch(move.parent)

        def recheck() -> str | None:
            try:
                current = _resolve(ctx, args)
                if (
                    current.source is not source
                    or current.destination() != move.destination()
                    or current.count != move.count
                ):
                    return "The Move source or destination changed. Please try again."
            except ValueError as exc:
                return str(exc)
            return None

        plan.checks.append(recheck)
        result = source
        if (
            move.receiver is not None
            and (
                stack := runtime.inventory.joinable(
                    move.receiver, source, move.count, plan
                )
            )
            is not None
        ):
            runtime.inventory.plan_merge(plan, source, stack, move.count)
            result = stack
        elif move.count == source.quantity:
            plan.moves[source.id] = move.destination()
        else:
            result = runtime.inventory.plan_split(
                plan, source, move.count, carrier=move.receiver, position=move.position
            )
            result.parentItemId = move.parent.id if move.parent else None
        plan.acquisition_recipient = move.receiver
        if error := await runtime.inventory.apply(plan):
            raise ValueError(error)
        if before[0] is None and move.parent is None:
            if before[1] is None and move.receiver is not None:
                runtime.rules.fire("picked_up", result, move.receiver)
            elif before[1] is not None and move.receiver is None:
                runtime.rules.fire("dropped", result, ctx.actor)
            elif (
                before[1] is not None
                and move.receiver is not None
                and before[1] != move.receiver.id
            ):
                runtime.rules.fire(
                    "handed",
                    result,
                    ctx.actor,
                    event={
                        "values": {
                            "recipient": move.receiver.username
                            or move.receiver.nickname
                        }
                    },
                )
        return None
    except ValueError as exc:
        message = str(exc)
        if ctx.actor is not None and ctx.engine._live(ctx.actor):
            await runtime.send_text_to(ctx.actor, f"Nothing was moved: {message}")
        return message
