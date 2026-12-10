"""Calls, doors, rides and sounds for World Builder elevators.

Authored settings and the last landing live in `ElevatorService`; everything
else about a car (door state, queue, travel position) is runtime state held here
and published to clients as `Elevator.live`.
"""

from __future__ import annotations

import asyncio
import logging
from collections.abc import Awaitable, Callable, Iterable
from dataclasses import dataclass
from math import ceil, hypot
from typing import Literal

from .acoustic_zones import (
    client_acoustic_zone_id,
    client_position_packet,
    floor_acoustic_zone_id,
)
from .client import ClientConnection
from .delivery import Delivery
from .elevator_service import ElevatorService
from .protocol_models.audio import ElevatorAcousticPhase, WorldSoundPacket
from .protocol_models.builder import ElevatorUpsertPacket
from .protocol_models.player import BroadcastPositionPacket
from .protocol_models.spaces import (
    Elevator,
    ElevatorLive,
    ElevatorPassengerPacket,
    ElevatorPositionPacket,
    ElevatorResultPacket,
    ElevatorStatusPacket,
    ElevatorStop,
    ElevatorTarget,
)
from .runtime_tasks import RuntimeTasks

DOOR_OPEN_SOUND_SECONDS = 2.563107
DOOR_CLOSE_SOUND_SECONDS = 3.765601
TRAVEL_UPDATE_SECONDS = 0.25
# The floor list's Open door choice; no stop id has a hyphen.
OPEN_DOOR = "open-door"
ANNOUNCE_RADIUS = 20

LOGGER = logging.getLogger("chgrid.server.elevator")

Phase = Literal["opening", "arriving", "closing"]


def elevator_acoustic_zone_id(elevator_id: str) -> str:
    """Return the zone shared by a car and the people inside it."""
    return f"elevator:{elevator_id}"


def set_elevator_membership(client: ClientConnection, elevator_id: str | None) -> None:
    """Commit elevator occupancy and the corresponding acoustic zone together."""
    client.elevator_id = elevator_id
    client.acoustic_enclosure_zone_id = (
        elevator_acoustic_zone_id(elevator_id) if elevator_id is not None else None
    )


@dataclass(frozen=True)
class ElevatorCallbacks:
    """Server services the elevator runtime uses."""

    iter_clients: Callable[[], Iterable[ClientConnection]]
    delivery: Delivery
    request_state_save: Callable[[], None]
    persist_client_position: Callable[[ClientConnection], None]
    sync_carried: Callable[[ClientConnection], Awaitable[None]]
    now_ms: Callable[[], int]
    floor_name: Callable[[int, int, int], str]
    landing_position: Callable[[int, int, int], tuple[int, int, int] | None]
    fallback_spawn: Callable[[], tuple[int, int, int]]
    can_use: Callable[[ClientConnection], bool]


class ElevatorRuntime:
    """Own each car's live state and the task that advances it."""

    def __init__(self, service: ElevatorService, callbacks: ElevatorCallbacks) -> None:
        """Bind the runtime to the authored elevators and server services."""
        self.service = service
        self.callbacks = callbacks
        self.delivery = callbacks.delivery
        self._work = RuntimeTasks()
        self._tasks: dict[str, asyncio.Task[None]] = {}
        self._live: dict[str, ElevatorLive] = {}
        self._phases: dict[str, tuple[Phase, int, float]] = {}

    # ----- public projection -------------------------------------------------

    def live(self, elevator_id: str) -> ElevatorLive:
        """Return a car's live state, parked with the door shut by default."""
        return self._live.setdefault(elevator_id, ElevatorLive())

    def public(self, elevator: Elevator) -> Elevator:
        """Attach the current car state to an elevator for clients."""
        live = self.live(elevator.id).model_copy(
            update={
                "acousticPhase": self.acoustic_phase(elevator.id),
                "controls": self.destination_controls(elevator),
            }
        )
        return elevator.model_copy(update={"live": live})

    def upsert_packet(self, elevator: Elevator) -> ElevatorUpsertPacket:
        """Return the broadcast for one elevator's current state."""
        from .builder_list import with_list_entry

        return ElevatorUpsertPacket(elevator=with_list_entry(self.public(elevator)))

    def car_position(self, elevator: Elevator) -> tuple[int, int, int]:
        """Return the car's square: where it is on the way while moving, else its landing."""
        live = self.live(elevator.id)
        if live.travelX is None or live.travelY is None or live.travelZ is None:
            landing = elevator.landing
            return landing.x, landing.y, landing.z
        return live.travelX, live.travelY, live.travelZ

    def acoustic_phase(self, elevator_id: str) -> ElevatorAcousticPhase | None:
        """Sample the live door phase for upserts, late joins and reconnects."""
        phase = self._phases.get(elevator_id)
        if phase is None or phase[0] != self.live(elevator_id).state:
            return None
        state, started, duration = phase
        return ElevatorAcousticPhase(
            id=started,
            state=state,
            elapsedMs=max(0, self.callbacks.now_ms() - started),
            durationMs=duration * 1000,
        )

    def available_actions(self, client: ClientConnection) -> list[ElevatorTarget]:
        """Offer the car this player is in, or one with a stop on their square."""
        if client.elevator_id is not None:
            elevator = self.service.elevators.get(client.elevator_id)
        else:
            elevator = self.service.at(client.x, client.y, client.z)
        if elevator is None:
            return []
        return [
            ElevatorTarget(
                elevatorId=elevator.id,
                label=elevator.name,
                secondaryLabel=f"Status of {elevator.name}",
            )
        ]

    def status(self, elevator: Elevator) -> str:
        """Describe the landing, door and any trip using names at the shaft."""
        live = self.live(elevator.id)
        landing = elevator.landing
        current = self._name(landing)
        if live.state == "moving":
            target = elevator.stop(live.targetStopId) or landing
            direction = self._direction(
                elevator, self._index(elevator, target) > self._index(elevator, landing)
            )
            return (
                f"{elevator.name} is headed to {self._name(target)}, "
                f"traveling {direction}, from {current}."
            )
        door: str
        if live.state in {"opening", "arriving", "closing"}:
            door = "opening" if live.state == "arriving" else live.state
        else:
            door = "open" if live.doorOpen else "closed"
        return f"{elevator.name} is at {current}, door {door}."

    def destination_controls(self, elevator: Elevator) -> dict:
        """Project the stop chooser from the car's actual travel state."""
        live = self.live(elevator.id)
        moving = live.state == "moving"
        reference = (elevator.stop(live.targetStopId) if moving else None) or (
            elevator.landing
        )
        here = self._index(elevator, reference)
        options = []
        for index, stop in enumerate(elevator.stops):
            if stop.id == reference.id or stop.bypass:
                continue
            direction = self._direction(elevator, index > here)
            if moving:
                vertical = self._vertical(elevator)
                direction = (
                    ("above" if index > here else "below")
                    if vertical
                    else ("after" if index > here else "before")
                ) + " destination"
            options.append(
                {
                    "id": stop.id,
                    "label": f"{self._short_name(stop)}, {self._where(elevator, stop)}, {direction}",
                    "tooltip": f"Request this elevator stop at {self._where(elevator, stop, spoken=True)}.",
                }
            )
        if live.state == "idle" and not live.doorOpen:
            # The shut car's list keeps a way out.
            options.insert(
                0,
                {
                    "id": OPEN_DOOR,
                    "label": "Open door",
                    "tooltip": "Open the door here so you can step out.",
                },
            )
        label = "traveling to" if moving else "current stop"
        return {
            "title": f"Choose floor, {label} {self._short_name(reference)}, {self._where(elevator, reference)}",
            "options": options,
            "autoOpen": len(elevator.served) > 2,
        }

    # ----- authoring guards --------------------------------------------------

    def busy(self, elevator_id: str) -> bool:
        """Return whether the car is moving, has calls waiting or has riders."""
        live = self.live(elevator_id)
        return (
            live.state != "idle"
            or bool(live.requestedStopIds)
            or any(c.elevator_id == elevator_id for c in self.callbacks.iter_clients())
        )

    def guard(self, current: Elevator, edited: Elevator | None) -> None:
        """Keep stops and the shaft fixed while the car is in use."""
        # Names can change any time; the route itself only while the car is free.
        if edited is not None and [
            s.model_copy(update={"name": ""}) for s in edited.stops
        ] == [s.model_copy(update={"name": ""}) for s in current.stops]:
            return
        if self.busy(current.id):
            raise ValueError(
                "Stops can only be changed while the elevator is idle, empty, and has no pending calls."
                if edited is not None
                else "The elevator cannot be deleted while moving or occupied."
            )

    async def removed(self, elevator_id: str) -> None:
        """Forget a deleted elevator's car."""
        await self.cancel(elevator_id)
        self._live.pop(elevator_id, None)

    # ----- lifecycle ---------------------------------------------------------

    def shutdown(self) -> Awaitable[None]:
        """Cancel every car's task; live state resets to parked."""
        self._tasks.clear()
        self._phases.clear()
        self._live.clear()
        return self._work.close()

    async def cancel(self, elevator_id: str) -> None:
        """Cancel one car's task, if any."""
        self._phases.pop(elevator_id, None)
        task = self._tasks.pop(elevator_id, None)
        if task is None:
            return
        task.cancel()
        await asyncio.gather(task, return_exceptions=True)

    def prepare_disconnect(self, client: ClientConnection) -> None:
        """Return a leaving rider to the car's last landing before they are saved."""
        if not client.elevator_id:
            return
        position = self.recovery_position(client)
        if position is not None:
            client.x, client.y, client.z = position
        set_elevator_membership(client, None)

    def recovery_position(
        self, client: ClientConnection
    ) -> tuple[int, int, int] | None:
        """Find a supported place for a rider at the car's last landing."""
        if not client.elevator_id:
            return None
        elevator = self.service.elevators.get(client.elevator_id)
        if elevator is not None:
            stop = elevator.landing
            landing = self.callbacks.landing_position(stop.x, stop.y, stop.z)
        else:
            landing = self.callbacks.landing_position(client.x, client.y, client.z)
        return landing if landing is not None else self.callbacks.fallback_spawn()

    # ----- requests ----------------------------------------------------------

    async def handle_use(
        self, client: ClientConnection, elevator_id: str, secondary: bool
    ) -> None:
        """Apply a use or status request after rechecking where the player is."""
        elevator = self.service.elevators.get(elevator_id)
        if not self.callbacks.can_use(client):
            await self._result(
                client, "Not authorized to use items.", elevator_id, ok=False
            )
            return
        if elevator is None or not self._reachable(client, elevator):
            await self._result(
                client, "That elevator is not here.", elevator_id, ok=False
            )
            return
        if secondary:
            await self._result(client, self.status(elevator), elevator.id)
            return
        if await self._refuse_unfinished(client, elevator):
            return
        await self.use(client, elevator)

    async def select_stop(
        self, client: ClientConnection, elevator_id: str, stop_id: str
    ) -> None:
        """Queue a stop requested by a rider still in this car."""
        elevator = self.service.elevators.get(elevator_id)
        if not self.callbacks.can_use(client):
            await self._result(
                client, "Not authorized to use items.", elevator_id, ok=False
            )
            return
        if elevator is None or client.elevator_id != elevator.id:
            await self._result(
                client,
                "Enter the elevator before choosing a floor.",
                elevator_id,
                ok=False,
            )
            return
        if await self._refuse_unfinished(client, elevator):
            return
        live = self.live(elevator.id)
        if stop_id == OPEN_DOOR:
            if live.state == "idle" and not live.doorOpen:
                await self._begin_opening(elevator)
                await self._result(
                    client, f"The {elevator.name} door is opening.", elevator.id
                )
            else:
                await self._result(client, self.status(elevator), elevator.id)
            return
        stop = elevator.stop(stop_id)
        if stop is None or stop.bypass:
            await self._result(
                client, "That elevator stop is unavailable.", elevator.id, ok=False
            )
            return
        if stop.id == elevator.landingStopId and live.state != "moving":
            await self._result(client, "Already at that stop.", elevator.id)
            return
        if not self._queue(elevator, stop.id):
            await self._result(client, "That stop is already requested.", elevator.id)
            return
        idle = live.state == "idle"
        if idle:
            self._depart(elevator)
        await self._publish(elevator)
        if idle:
            self._restart_task(elevator.id)
        await self._result(client, f"Requested {self._name(stop)}.", elevator.id)

    async def _refuse_unfinished(
        self, client: ClientConnection, elevator: Elevator
    ) -> bool:
        """Refuse service while two stops share a square, which World issues lists.

        The route edits stay open (the car is idle and empty), so the builder can
        finish it.
        """
        if not elevator.shared_squares:
            return False
        x, y, z = elevator.shared_squares[0]
        await self._result(
            client,
            f"{elevator.name} is unfinished: it has more than one stop at {x}, {y}, {z}.",
            elevator.id,
            ok=False,
        )
        return True

    async def use(self, client: ClientConnection, elevator: Elevator) -> None:
        """Apply one context-sensitive call, enter, open or exit."""
        live = self.live(elevator.id)
        state = "opening" if live.state == "arriving" else live.state
        landing = elevator.landing
        if client.elevator_id == elevator.id:
            await self._use_inside(client, elevator, state)
            return
        if client.elevator_id is not None:
            await self._result(
                client, "Exit your current elevator first.", elevator.id, ok=False
            )
            return
        here = elevator.served_at(client.x, client.y, client.z)
        if here is None:
            await self._result(
                client, "The elevator does not stop here.", elevator.id, ok=False
            )
            return
        called = f"You call {elevator.name}."
        if state == "moving":
            if self._queue(elevator, here.id):
                await self._publish(elevator)
            await self._result(client, called, elevator.id)
            return
        if state in {"opening", "closing"}:
            if here.id != landing.id:
                if self._queue(elevator, here.id):
                    await self._publish(elevator)
                await self._result(client, called, elevator.id)
                return
            await self._result(
                client, f"The {elevator.name} door is {state}.", elevator.id
            )
            return
        if here.id != landing.id:
            queued = self._queue(elevator, here.id)
            if state == "door_open":
                if queued:
                    await self._publish(elevator)
                await self._result(client, called, elevator.id)
                return
            if not self._depart(elevator):
                return
            await self._publish(elevator)
            self._restart_task(elevator.id)
            await self._result(client, called, elevator.id)
            return
        if not live.doorOpen:
            await self._begin_opening(elevator)
            await self._result(
                client, f"The {elevator.name} door is opening.", elevator.id
            )
            return
        await self._enter(client, elevator)

    async def _use_inside(
        self, client: ClientConnection, elevator: Elevator, state: str
    ) -> None:
        live = self.live(elevator.id)
        if state == "moving":
            await self._result(client, "The elevator is moving.", elevator.id)
            return
        if state in {"opening", "closing"}:
            await self._result(
                client, f"The {elevator.name} door is {state}.", elevator.id
            )
            return
        if not live.doorOpen:
            if state == "idle" and len(elevator.served) > 2:
                # Enter in a shut car with floors to choose reopens the list,
                # which starts with Open door.
                await self.delivery.send(
                    client,
                    ElevatorStatusPacket(
                        elevatorId=elevator.id, event="choose", z=client.z
                    ),
                )
                return
            await self._begin_opening(elevator)
            await self._result(
                client, f"The {elevator.name} door is opening.", elevator.id
            )
            return
        stop = elevator.landing
        landing = self.callbacks.landing_position(stop.x, stop.y, stop.z)
        if landing is None:
            await self._result(
                client,
                "There is no platform below this exit. You remain aboard.",
                elevator.id,
            )
            return
        set_elevator_membership(client, None)
        client.x, client.y, client.z = landing
        client.last_position_update_ms = self.callbacks.now_ms()
        self.callbacks.persist_client_position(client)
        position = self._prepare_rider_position(client)
        await self.callbacks.sync_carried(client)
        await self._broadcast_rider_position(client, position)
        await self._announce_passenger(client, elevator, "left", stop)
        await self.delivery.send(
            client,
            ElevatorStatusPacket(elevatorId=elevator.id, event="exited", z=client.z),
        )
        on_stop = client.z == stop.z
        verb = "exit" if on_stop else "exit and fall from"
        place = (
            self._name(stop)
            if on_stop
            else self.callbacks.floor_name(client.x, client.y, client.z)
        )
        await self._result(
            client, f"You {verb} {elevator.name} at {place}.", elevator.id
        )

    async def _enter(self, client: ClientConnection, elevator: Elevator) -> None:
        landing = elevator.landing
        set_elevator_membership(client, elevator.id)
        client.incline_id = None
        client.incline_progress = None
        served = elevator.served
        if len(served) == 2 and landing in served:
            other = next(s for s in served if s.id != landing.id)
            self._queue(elevator, other.id)
        await self.delivery.broadcast(client_position_packet(client))
        await self._announce_passenger(client, elevator, "entered", landing)
        await self._publish(elevator)
        self._restart_task(elevator.id)
        seconds = elevator.doorOpenSeconds
        label = f"{seconds:g} second" + ("" if seconds == 1 else "s")
        await self._result(
            client,
            f"You enter {elevator.name}. The door will close in {label}.",
            elevator.id,
        )
        await self.delivery.send(
            client,
            ElevatorStatusPacket(elevatorId=elevator.id, event="entered", z=landing.z),
        )

    # ----- the car's cycle ---------------------------------------------------

    async def run_cycle(self, elevator_id: str) -> None:
        """Advance one car through travel, arrival and door timing."""
        try:
            while True:
                elevator = self.service.elevators.get(elevator_id)
                if elevator is None:
                    return
                live = self.live(elevator_id)
                state = live.state
                if state == "moving":
                    target = elevator.stop(live.targetStopId)
                    if target is None:
                        raise ValueError("The elevator's destination was removed.")
                    await self._travel(elevator, elevator.landing, target)
                    elevator = self.service.elevators.get(elevator_id)
                    if elevator is None:
                        return
                    self.service.elevators[elevator_id] = elevator = (
                        elevator.model_copy(update={"landingStopId": target.id})
                    )
                    live.targetStopId = None
                    live.travelX = live.travelY = live.travelZ = None
                    live.doorOpen = False
                    self._begin_phase(elevator_id, "arriving", DOOR_OPEN_SOUND_SECONDS)
                    await self._publish(elevator)
                    await self._move_occupants(elevator, target)
                    await self._opening_sounds(elevator)
                    continue
                if state in {"opening", "arriving"}:
                    await self._work.sleep(DOOR_OPEN_SOUND_SECONDS)
                    self._phases.pop(elevator_id, None)
                    live.state = "door_open"
                    live.doorOpen = True
                    await self._publish(elevator)
                    if state == "arriving":
                        await self._announce_arrival(elevator)
                    continue
                if state == "door_open":
                    await self._work.sleep(elevator.doorOpenSeconds)
                    elevator = self.service.elevators.get(elevator_id)
                    if elevator is None:
                        return
                    self._begin_phase(elevator_id, "closing", DOOR_CLOSE_SOUND_SECONDS)
                    live.doorOpen = False
                    await self._publish(elevator)
                    await self._sound(elevator, "/sounds/elevator_close.ogg")
                    continue
                if state == "closing":
                    await self._work.sleep(DOOR_CLOSE_SOUND_SECONDS)
                    self._phases.pop(elevator_id, None)
                    departing = self._depart(elevator)
                    if not departing:
                        live.state = "idle"
                    await self._publish(elevator)
                    if not departing:
                        return
                    continue
                return
        except asyncio.CancelledError:
            return
        except Exception:
            LOGGER.exception("elevator cycle failed elevator_id=%s", elevator_id)
            await self._return_to_idle(elevator_id)
        finally:
            current = self._tasks.get(elevator_id)
            if current is asyncio.current_task():
                self._tasks.pop(elevator_id, None)

    async def _travel(
        self, elevator: Elevator, origin: ElevatorStop, destination: ElevatorStop
    ) -> None:
        """Carry riders along the route from one stop to another.

        The car passes the stops between them in order without opening, moving
        in a straight line along each leg at the elevator's speed.
        """
        live = self.live(elevator.id)
        live.travelX, live.travelY, live.travelZ = origin.x, origin.y, origin.z
        start, end = self._index(elevator, origin), self._index(elevator, destination)
        route = (
            elevator.stops[start : end + 1]
            if end >= start
            else elevator.stops[end : start + 1][::-1]
        )
        last = (origin.x, origin.y, origin.z)
        for leg_start, leg_end in zip(route, route[1:]):
            dx, dy, dz = (
                leg_end.x - leg_start.x,
                leg_end.y - leg_start.y,
                leg_end.z - leg_start.z,
            )
            length = hypot(dx, dy, dz)
            seconds = length / elevator.speed
            updates = max(1, min(ceil(length), ceil(seconds / TRAVEL_UPDATE_SECONDS)))
            for index in range(1, updates + 1):
                await self._work.sleep(seconds / updates)
                place = (
                    round(leg_start.x + dx * index / updates),
                    round(leg_start.y + dy * index / updates),
                    round(leg_start.z + dz * index / updates),
                )
                # The destination itself is reached by arriving, not by passing.
                if place == last or (leg_end is destination and index == updates):
                    continue
                last = place
                await self._travel_position(elevator, *place)

    async def _travel_position(
        self, elevator: Elevator, x: int, y: int, z: int
    ) -> None:
        """Move the car and its riders to one square on the way."""
        live = self.live(elevator.id)
        live.travelX, live.travelY, live.travelZ = x, y, z
        await self.delivery.broadcast(
            ElevatorPositionPacket(elevatorId=elevator.id, x=x, y=y, z=z)
        )
        for rider in tuple(self.callbacks.iter_clients()):
            if rider.elevator_id != elevator.id:
                continue
            rider.x, rider.y, rider.z = x, y, z
            position = self._prepare_rider_position(rider)
            await self.callbacks.sync_carried(rider)
            await self._broadcast_rider_position(rider, position)
            await self.delivery.send(
                rider,
                ElevatorStatusPacket(elevatorId=elevator.id, event="moving", z=z),
            )

    async def _move_occupants(self, elevator: Elevator, stop: ElevatorStop) -> None:
        """Place riders and carried items at the landing as the doors start opening."""
        riders = [
            r for r in self.callbacks.iter_clients() if r.elevator_id == elevator.id
        ]
        for rider in riders:
            rider.x, rider.y, rider.z = stop.x, stop.y, stop.z
            rider.last_position_update_ms = self.callbacks.now_ms()
            self.callbacks.persist_client_position(rider)
            await self.callbacks.sync_carried(rider)
        positions = [self._prepare_rider_position(rider) for rider in riders]
        for rider, position in zip(riders, positions, strict=True):
            if rider.elevator_id == elevator.id:
                await self._broadcast_rider_position(rider, position)

    async def _announce_arrival(self, elevator: Elevator) -> None:
        """Tell riders when the open car can be left."""
        stop = elevator.landing
        message = f"{elevator.name} arrives at {self._name(stop)}. The door opens."
        for rider in tuple(self.callbacks.iter_clients()):
            if rider.elevator_id == elevator.id:
                await self.delivery.send(
                    rider,
                    ElevatorStatusPacket(
                        elevatorId=elevator.id,
                        event="arrived",
                        z=stop.z,
                        message=message,
                    ),
                )

    async def _return_to_idle(self, elevator_id: str) -> None:
        """Park a car whose cycle failed at its last landing with the door closed.

        Riders and carried items go to that landing too, since the failure may
        have left them at a travel height. Positions are broadcast, not saved,
        because saving may be what failed.
        """
        if self._tasks.get(elevator_id) is asyncio.current_task():
            self._tasks.pop(elevator_id, None)
        elevator = self.service.elevators.get(elevator_id)
        if elevator is None:
            return
        self._phases.pop(elevator_id, None)
        self._live[elevator_id] = ElevatorLive()
        stop = elevator.landing
        riders = [
            r for r in self.callbacks.iter_clients() if r.elevator_id == elevator_id
        ]
        ejected: list[ClientConnection] = []
        for rider in riders:
            landing = self.callbacks.landing_position(stop.x, stop.y, stop.z)
            if landing is None or landing[2] != stop.z:
                rider.x, rider.y, rider.z = landing or self.callbacks.fallback_spawn()
                set_elevator_membership(rider, None)
                ejected.append(rider)
            else:
                rider.x, rider.y, rider.z = stop.x, stop.y, stop.z
            await self.callbacks.sync_carried(rider)
        positions = [self._prepare_rider_position(rider) for rider in riders]
        await self._publish(elevator, save=False)
        for rider, position in zip(riders, positions, strict=True):
            if not any(c is rider for c in self.callbacks.iter_clients()):
                continue
            await self._broadcast_rider_position(rider, position)
            if rider in ejected and rider.elevator_id is None:
                await self._announce_passenger(rider, elevator, "left", stop)
                place = self.callbacks.floor_name(rider.x, rider.y, rider.z)
                await self.delivery.send(
                    rider,
                    ElevatorStatusPacket(
                        elevatorId=elevator.id,
                        event="exited",
                        z=rider.z,
                        message=f"{elevator.name} stopped unexpectedly. You are at {place}.",
                    ),
                )

    # ----- helpers -----------------------------------------------------------

    def _reachable(self, client: ClientConnection, elevator: Elevator) -> bool:
        return client.elevator_id == elevator.id or (
            client.elevator_id is None
            and elevator.served_at(client.x, client.y, client.z) is not None
        )

    @staticmethod
    def _index(elevator: Elevator, stop: ElevatorStop) -> int:
        return next(i for i, s in enumerate(elevator.stops) if s.id == stop.id)

    @staticmethod
    def _vertical(elevator: Elevator) -> bool:
        """Whether every stop is in one shaft, so up and down describe the route."""
        return len({(s.x, s.y) for s in elevator.stops}) == 1

    def _direction(self, elevator: Elevator, later: bool) -> str:
        """Up or down in a shaft; forward or back along any other route."""
        if self._vertical(elevator):
            return "up" if later else "down"
        return "forward" if later else "back"

    def _where(
        self, elevator: Elevator, stop: ElevatorStop, *, spoken: bool = False
    ) -> str:
        """A stop's height in a shaft, or its coordinates on any other route."""
        if self._vertical(elevator):
            return f"height {stop.z}" if spoken else str(stop.z)
        return f"{stop.x}, {stop.y}, {stop.z}"

    def _name(self, stop: ElevatorStop) -> str:
        """A stop's authored name, else the name of the floor it opens onto."""
        return stop.name or self.callbacks.floor_name(stop.x, stop.y, stop.z)

    def _short_name(self, stop: ElevatorStop) -> str:
        name = self._name(stop)
        return "open air" if name == f"open air at z {stop.z}" else name

    def _queue(self, elevator: Elevator, stop_id: str) -> bool:
        """Append a new request, leaving existing requests untouched."""
        live = self.live(elevator.id)
        if stop_id == live.targetStopId or stop_id in live.requestedStopIds:
            return False
        live.requestedStopIds.append(stop_id)
        return True

    def _next(self, elevator: Elevator, *, consume: bool) -> ElevatorStop | None:
        """Find the next requested stop, consuming the queue only on departure."""
        live = self.live(elevator.id)
        for index, stop_id in enumerate(live.requestedStopIds):
            stop = elevator.stop(stop_id)
            # A stop bypassed since it was requested is never a destination.
            if (
                stop is not None
                and not stop.bypass
                and stop.id != elevator.landingStopId
            ):
                if consume:
                    live.requestedStopIds = live.requestedStopIds[index + 1 :]
                return stop
        if consume:
            live.requestedStopIds = []
        return None

    def _depart(self, elevator: Elevator) -> bool:
        """Start toward the next requested stop, if there is one."""
        target = self._next(elevator, consume=True)
        live = self.live(elevator.id)
        if target is None:
            live.targetStopId = None
            return False
        live.state = "moving"
        live.targetStopId = target.id
        live.doorOpen = False
        return True

    def _begin_phase(self, elevator_id: str, state: Phase, duration: float) -> None:
        """Set the door state and the acoustic phase's timeline together."""
        self.live(elevator_id).state = state
        self._phases[elevator_id] = (state, self.callbacks.now_ms(), duration)

    async def _begin_opening(self, elevator: Elevator) -> None:
        self._begin_phase(elevator.id, "opening", DOOR_OPEN_SOUND_SECONDS)
        self.live(elevator.id).doorOpen = False
        await self._publish(elevator)
        await self._opening_sounds(elevator)
        self._restart_task(elevator.id)

    async def _opening_sounds(self, elevator: Elevator) -> None:
        """Play the direction chime and the door together at the landing.

        The chime says whether the next stop comes later or earlier in the
        stop order; with nothing requested, the car heads back from the last stop.
        """
        here = self._index(elevator, elevator.landing)
        next_stop = self._next(elevator, consume=False)
        backward = (
            self._index(elevator, next_stop) < here
            if next_stop is not None
            else here == len(elevator.stops) - 1
        )
        chime = "/sounds/elevator_down.ogg" if backward else "/sounds/elevator_up.ogg"
        await self._sound(elevator, chime)
        await self._sound(elevator, "/sounds/elevator_open.ogg")

    async def _sound(self, elevator: Elevator, sound: str) -> None:
        """Play a car sound heard alike by riders and people at the landing.

        Riders get it in the cabin's zone, so a closing door doesn't muffle it.
        """
        stop = elevator.landing
        packet = WorldSoundPacket(
            type="world_sound",
            sound=sound,
            x=stop.x,
            y=stop.y,
            z=stop.z,
            acousticZoneId=floor_acoustic_zone_id(stop.z),
            range=elevator.emitRange,
        )
        cabin = packet.model_copy(
            update={"acousticZoneId": elevator_acoustic_zone_id(elevator.id)}
        )
        await asyncio.gather(
            *(
                self.delivery.send(
                    listener, cabin if listener.elevator_id == elevator.id else packet
                )
                for listener in tuple(self.callbacks.iter_clients())
            )
        )

    async def _announce_passenger(
        self,
        passenger: ClientConnection,
        elevator: Elevator,
        event: Literal["entered", "left"],
        doorway: ElevatorStop,
    ) -> None:
        """Tell riders and people near the doorway who got on or off."""
        packet = ElevatorPassengerPacket(
            elevatorId=elevator.id,
            playerId=passenger.id,
            event=event,
            message=f"{passenger.nickname} {event} {elevator.name}.",
        )
        recipients = [
            listener
            for listener in tuple(self.callbacks.iter_clients())
            if listener is not passenger
            and (
                listener.elevator_id == elevator.id
                or (
                    listener.elevator_id is None
                    and listener.z == doorway.z
                    and hypot(listener.x - doorway.x, listener.y - doorway.y)
                    <= ANNOUNCE_RADIUS
                )
            )
        ]
        await asyncio.gather(*(self.delivery.send(r, packet) for r in recipients))

    def _prepare_rider_position(
        self, rider: ClientConnection
    ) -> BroadcastPositionPacket:
        """Commit placement before another sound can query the listener index."""
        position = client_position_packet(rider)
        self.delivery.prepare(position)
        return position

    async def _broadcast_rider_position(
        self, rider: ClientConnection, position: BroadcastPositionPacket
    ) -> None:
        """Publish the prepared position, refreshing it if the rider moved again."""
        if (
            position.x,
            position.y,
            position.z,
            position.facingDeg,
            position.acousticZoneId,
            position.ridingTravelatorId,
        ) != (
            rider.x,
            rider.y,
            rider.z,
            rider.facing_deg,
            client_acoustic_zone_id(rider),
            rider.riding_travelator_id,
        ):
            position = client_position_packet(rider)
        await self.delivery.broadcast(position)

    async def _publish(self, elevator: Elevator, *, save: bool = True) -> None:
        """Broadcast the car's state, saving its landing."""
        if save:
            self.callbacks.request_state_save()
        if self.service.elevators.get(elevator.id) is not None:
            await self.delivery.broadcast(
                self.upsert_packet(self.service.elevators[elevator.id])
            )

    def _restart_task(self, elevator_id: str) -> None:
        existing = self._tasks.get(elevator_id)
        if existing is not None and existing is not asyncio.current_task():
            existing.cancel()
        self._tasks[elevator_id] = self._work.spawn(
            elevator_id, self.run_cycle(elevator_id)
        )

    async def _result(
        self,
        client: ClientConnection,
        message: str,
        elevator_id: str,
        *,
        ok: bool = True,
    ) -> None:
        await self.delivery.send(
            client, ElevatorResultPacket(ok=ok, message=message, elevatorId=elevator_id)
        )
