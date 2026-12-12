"""Canonical dynamic rule choices and revalidation of accepted identities."""

from __future__ import annotations

import math
from collections import Counter
from dataclasses import dataclass, replace
from types import MappingProxyType
from typing import Any, Literal, Mapping, overload

from ..client import ClientConnection
from ..item_geometry import list_item_point
from ..item_protection import locked
from ..item_targets import nearby_items
from ..locate import distance_squared, locatable_users
from ..protocol_models.items import WorldItem
from .holdings import matches
from .registry import RuleContext, RuleSelection

ITEM_SOURCES = ("held", "square", "nearby_items", "contained")
NEARBY_SOURCES = ("nearby_items", "nearby_users")
CHOICE_SOURCES = [
    {
        "id": "text",
        "label": "Text list",
        "tooltip": "Offer the written comma-separated answers.",
    },
    {
        "id": "held",
        "label": "Held items",
        "tooltip": "Offer matching items the person choosing is carrying.",
    },
    {
        "id": "square",
        "label": "Items on current square",
        "tooltip": "Offer matching ground items reachable on the person's current square.",
    },
    {
        "id": "nearby_items",
        "label": "Nearby items",
        "tooltip": "Offer matching ground items within Range of the person choosing.",
    },
    {
        "id": "contained",
        "label": "Contained items",
        "tooltip": "Offer direct contents of this rule's item that its author may access.",
    },
    {
        "id": "online_users",
        "label": "Online users",
        "tooltip": "Offer other connected people visible in the world.",
    },
    {
        "id": "sound_library",
        "label": "Sound library",
        "tooltip": "Offer recordings and playlists that can play as one sound.",
    },
    {
        "id": "nearby_users",
        "label": "Nearby users",
        "tooltip": "Offer other connected people within Range of the person choosing.",
    },
]


@dataclass(frozen=True)
class ChoiceCandidate:
    """One displayed label and the stable identity its answer selects."""

    selection: RuleSelection
    label: str

    @property
    def key(self) -> str:
        """An opaque answer distinct from any authored title or nickname."""
        return f"{self.selection.kind}:{self.selection.id}"


def _author_may_access(ctx: RuleContext, child: WorldItem) -> bool:
    runtime = ctx.engine.runtime
    author = str(ctx.rule.get("authorId", ""))
    if author == "preset":
        author = ctx.item.createdBy
    administrator = runtime.account_may(author, "item.edit.any")
    current: WorldItem | None = child
    seen = set()
    while current is not None and current.id not in seen:
        seen.add(current.id)
        if locked(current, "edit", author, administrator):
            return False
        issuer = (
            current.protection is not None and current.protection.authorityId == author
        )
        if not administrator and not (
            (
                current.createdBy == author
                or issuer
                or runtime.inventory.issued_copy_allows_source(
                    current, ctx.item, author
                )
            )
            and runtime.account_may(author, "item.edit.own")
        ):
            return False
        if current.parentItemId is None:
            return current.id in runtime.items
        current = runtime.item_service.find_item(current.parentItemId)
    return False


def candidates(ctx: RuleContext, criteria: Mapping[str, Any]) -> list[ChoiceCandidate]:
    """Offer current source/filter/visibility matches in canonical world order."""
    actor, runtime = ctx.actor, ctx.engine.runtime
    if (
        actor is None
        or not actor.authenticated
        or not actor.world_ready
        or actor.revoked
        or actor.session_replaced
        or not ctx.engine._live(actor)
    ):
        return []
    source = criteria.get("choices_from", "text")
    settings = MappingProxyType(dict(criteria))
    choices = []
    if source == "sound_library":
        for sound in runtime.host.sound_library.catalog("one-shot"):
            choices.append(
                ChoiceCandidate(
                    RuleSelection("sound", sound["id"], settings), sound["name"]
                )
            )
    elif source in ("online_users", "nearby_users"):
        for peer in locatable_users(actor, runtime.clients.values()):
            if peer.session_replaced or runtime.get_client_by_id(peer.id) is not peer:
                continue
            if (
                source == "nearby_users"
                and distance_squared(actor, (peer.id, peer.x, peer.y, peer.z))
                > criteria["squares"] ** 2
            ):
                continue
            label = peer.nickname
            if peer.username and peer.username != peer.nickname:
                label += f", {peer.username}"
            choices.append(
                ChoiceCandidate(RuleSelection("user", peer.id, settings), label)
            )
    else:
        if source == "held":
            items = runtime.item_service.find_carried_items(actor.id)
        elif source == "square":
            items = [
                item
                for item in nearby_items(
                    runtime.items.values(), actor, on_incline=runtime.on_incline(actor)
                )
                if item.carrierId is None
            ]
        elif source == "nearby_items":
            items = [
                item
                for item in runtime.items.values()
                if (point := list_item_point(item, actor.x, actor.y, actor.z))
                is not None
                and math.dist(point, (actor.x, actor.y, actor.z)) <= criteria["squares"]
            ]
        elif source == "contained":
            items = [
                item
                for item in runtime.item_service.children(ctx.item.id)
                if _author_may_access(ctx, item)
            ]
        else:
            return []
        for item in items:
            if not matches(item, dict(criteria)):
                continue
            label = runtime.quantity_title(item)
            if source == "held":
                label += ", held by you"
            elif source == "contained":
                label += f", inside {ctx.item.title}"
            else:
                label += f", {item.x}, {item.y}, {item.z}"
            choices.append(
                ChoiceCandidate(RuleSelection("item", item.id, settings), label)
            )
    counts = Counter(choice.label for choice in choices)
    positions: Counter[str] = Counter()
    labelled = []
    for choice in choices:
        positions[choice.label] += 1
        if counts[choice.label] > 1:
            label = (
                f"{choice.label} ({positions[choice.label]} of {counts[choice.label]})"
            )
            choice = replace(choice, label=label)
        labelled.append(choice)
    return labelled


@overload
def resolve_selection(ctx: RuleContext, kind: Literal["item"]) -> WorldItem | None: ...


@overload
def resolve_selection(
    ctx: RuleContext, kind: Literal["user"]
) -> ClientConnection | None: ...


@overload
def resolve_selection(ctx: RuleContext, kind: Literal["sound"]) -> str | None: ...


def resolve_selection(
    ctx: RuleContext, kind: Literal["item", "user", "sound"]
) -> WorldItem | ClientConnection | str | None:
    """Resolve the accepted identity only while its original choice remains eligible."""
    selected = ctx.selection
    if selected is None or selected.kind != kind:
        return None
    if not any(
        choice.selection.id == selected.id and choice.selection.kind == kind
        for choice in candidates(ctx, selected.criteria)
    ):
        return None
    runtime = ctx.engine.runtime
    if kind == "item":
        return runtime.item_service.find_item(selected.id)
    if kind == "user":
        return runtime.get_client_by_id(selected.id)
    return f"sound:{selected.id}"
