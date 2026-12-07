"""Synchronous ownership of idle package registration, separate from active work."""

from __future__ import annotations

from collections.abc import Awaitable, Callable, Iterable
from inspect import iscoroutinefunction, signature
import logging

from ..acoustics import AcousticPoint
from ..proximity import Proximity
from ..world_events import EventKind, WorldEvent, WorldEvents

LOGGER = logging.getLogger(__name__)
Release = Callable[[], None]


class RuntimeRegistration:
    """Roll back idle synchronous resources; retain them across temporary shutdown.

    Factories must not start asynchronous work. Register each acquired resource
    immediately with own(). Once validated, automatic subscription capture ends;
    explicit permanent resources remain owned until dispose or constructor rollback.
    """

    def __init__(self, owner: str) -> None:
        self.owner = owner
        self._handles: dict[object, Release] = {}
        self._registering = True
        self._closed = False

    def own(self, release: Release) -> Release:
        """Own one synchronous release immediately and return an idempotent handle."""
        if not callable(release) or iscoroutinefunction(release):
            raise TypeError("Idle registration requires synchronous release handles.")
        signature(release).bind()
        if self._closed:
            release()
            raise RuntimeError("Runtime registration has been disposed.")
        token = object()
        self._handles[token] = release

        def release_owned() -> None:
            callback = self._handles.pop(token, None)
            if callback is not None:
                callback()

        return release_owned

    def capture(self, release: Release) -> Release:
        """Capture construction-time subscriptions; active subscriptions own their scopes."""
        return self.own(release) if self._registering or self._closed else release

    def seal(self) -> None:
        """Finish registration without retiring permanent synchronous resources."""
        self._registering = False

    def close(self) -> None:
        """Release in reverse acquisition order, isolating errors and preserving rollback."""
        self._closed = True
        for token in reversed(tuple(self._handles)):
            callback = self._handles.pop(token, None)
            if callback is not None:
                try:
                    callback()
                except Exception:
                    LOGGER.exception(
                        "runtime registration release failed owner=%s", self.owner
                    )


class RegisteredEvents:
    """A package's event access, with automatic rollback while being constructed."""

    def __init__(self, events: WorldEvents, registration: RuntimeRegistration) -> None:
        self._events = events
        self._registration = registration

    def scoped(self, registration: RuntimeRegistration) -> RegisteredEvents:
        """Retain the live bus while assigning one package's registration owner."""
        return RegisteredEvents(self._events, registration)

    def subscribe(
        self,
        owner: str,
        kinds: Iterable[EventKind],
        callback: Callable[[WorldEvent], Awaitable[None]],
    ) -> Release:
        """Subscribe with idle rollback or the active item/session lifecycle scope."""
        return self._registration.capture(
            self._events.subscribe(owner, kinds, callback)
        )

    async def publish(self, event: WorldEvent) -> None:
        """Publish a derived observational event, preserving normal ordering rules."""
        await self._events.publish(event)


class RegisteredProximity:
    """A package's named proximity watches with constructor rollback ownership."""

    def __init__(self, proximity: Proximity, registration: RuntimeRegistration) -> None:
        self._proximity = proximity
        self._registration = registration

    def scoped(self, registration: RuntimeRegistration) -> RegisteredProximity:
        """Retain the live index while assigning one package's registration owner."""
        return RegisteredProximity(self._proximity, registration)

    def watch(
        self,
        owner: str,
        identity: str,
        *,
        source_id: str,
        point: Callable[[], AcousticPoint | None],
        radius: float,
        callback: Callable[[WorldEvent], Awaitable[None]],
        source_actor: Callable[[], str | None] | None = None,
    ) -> Release:
        """Register an indexed watch and capture its release during construction."""
        return self._registration.capture(
            self._proximity.watch(
                owner,
                identity,
                source_id=source_id,
                point=point,
                radius=radius,
                callback=callback,
                source_actor=source_actor,
            )
        )

    async def refresh_source(self, source_id: str) -> None:
        """Reevaluate one changed source through the authoritative shared index."""
        await self._proximity.refresh_source(source_id)
