"""Ordered internal notifications of committed world changes and membership."""

from __future__ import annotations

from collections.abc import Awaitable, Callable, Iterable
from dataclasses import dataclass
from typing import Literal, get_args
from inspect import signature, iscoroutinefunction
import logging
import asyncio

LOGGER = logging.getLogger("chgrid.server.events")

EventKind = Literal[
    "movement",
    "region_membership",
    "item_used",
    "item_updated",
    "item_removed",
    "door_changed",
    "connected",
    "disconnected",
    "world_restored",
    "enter",
    "exit",
    "public_chat",
]


@dataclass(frozen=True)
class WorldEvent:
    """Describe an already committed change using stable entity identities."""

    kind: EventKind
    entity_id: str
    related_id: str | None = None
    # What was said, for public_chat.
    text: str | None = None


@dataclass(frozen=True)
class RuntimeSubscription:
    """Declare a package's named interest without replacing mutation handlers."""

    kinds: tuple[EventKind, ...]
    callback: Callable[[WorldEvent], Awaitable[None]]


class WorldEvents:
    """Deliver notifications serially in registration order without owning mutation."""

    def __init__(self) -> None:
        self._listeners: dict[
            object,
            tuple[str, frozenset[EventKind], Callable[[WorldEvent], Awaitable[None]]],
        ] = {}
        self._active: dict[asyncio.Task, list[WorldEvent]] = {}

    def subscribe(
        self,
        owner: str,
        kinds: Iterable[EventKind],
        callback: Callable[[WorldEvent], Awaitable[None]],
    ) -> Callable[[], None]:
        """Return an idempotent release handle for an owner-scoped subscription."""
        selected = frozenset(kinds)
        if not owner or not selected or not selected <= frozenset(get_args(EventKind)):
            raise ValueError(
                "World subscriptions require an owner and known event kinds."
            )
        if not callable(callback) or not iscoroutinefunction(callback):
            raise TypeError("World event callback must be asynchronous.")
        signature(callback).bind(WorldEvent("movement", "entity"))
        token = object()
        self._listeners[token] = (owner, selected, callback)

        def unsubscribe() -> None:
            self._listeners.pop(token, None)

        return unsubscribe

    def release(self, owner: str) -> None:
        """Remove all subscriptions owned by a deleted item or departed session."""
        for token, (identity, _, _) in tuple(self._listeners.items()):
            if identity == owner:
                del self._listeners[token]

    def clear(self) -> None:
        """Remove subscriptions during runtime teardown or world replacement."""
        self._listeners.clear()

    def release_scope(self, prefix: str) -> None:
        """Retire all owners in an explicit lifecycle scope such as item:."""
        for token, (owner, _, _) in tuple(self._listeners.items()):
            if owner.startswith(prefix):
                del self._listeners[token]

    async def publish(self, event: WorldEvent) -> None:
        """Await a snapshot in order; releases take effect before the next callback.

        Observer failures are logged and isolated: they cannot roll back a commit
        or prevent its packet delivery and remaining observers. Cancellation propagates.
        Derived notifications are delivered depth-first. Subscribers must not
        republish their triggering kind or mutate authoritative world state.
        """
        task = asyncio.current_task()
        if task is None:
            return
        chain = self._active.setdefault(task, [])
        if event in chain:
            LOGGER.error(
                "cyclic world event rejected kind=%s entity=%s",
                event.kind,
                event.entity_id,
            )
            return
        chain.append(event)
        try:
            for token, (owner, kinds, callback) in tuple(self._listeners.items()):
                if token in self._listeners and event.kind in kinds:
                    try:
                        await callback(event)
                    except Exception:
                        LOGGER.exception(
                            "world event observer failed owner=%s kind=%s entity=%s",
                            owner,
                            event.kind,
                            event.entity_id,
                        )
        finally:
            chain.pop()
            if not chain:
                del self._active[task]


class Membership:
    """Compare authoritative query results without duplicating spatial geometry."""

    def __init__(self) -> None:
        self._members: dict[str, frozenset[str]] = {}

    def update(
        self, entity_id: str, memberships: Iterable[str]
    ) -> tuple[WorldEvent, ...]:
        """Commit membership, reporting sorted exits before entries; edges belong to queries."""
        current = frozenset(memberships)
        previous = self._members.get(entity_id, frozenset())
        if current:
            self._members[entity_id] = current
        else:
            self._members.pop(entity_id, None)
        return tuple(
            [
                WorldEvent("exit", entity_id, member)
                for member in sorted(previous - current)
            ]
            + [
                WorldEvent("enter", entity_id, member)
                for member in sorted(current - previous)
            ]
        )

    def remove(self, entity_id: str) -> tuple[WorldEvent, ...]:
        """Forget a departed entity and report its final exits exactly once."""
        return self.update(entity_id, ())

    def clear(self) -> None:
        """Discard old-world memberships when restoring without synthesizing crossings."""
        self._members.clear()
