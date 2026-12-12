"""Authoritative player movement: walking, timed incline climbs and travelator pushes.

Every accepted step goes through ``MovementRuntime.step``. A ``Motion`` says
what drives the step and what surface carries it, and those two choices are
independent: a player or a belt can move across flat ground or along an
incline. Support, cadence, walls, contact sounds, boarding, persistence and
publication are decided once for every combination.
"""

from __future__ import annotations

import asyncio
from collections.abc import Awaitable, Callable
from dataclasses import dataclass, field
import logging
from math import floor
from typing import Literal

from .acoustic_zones import (
    adjacent_wall_cell,
    client_acoustic_zone_id,
    client_position_packet,
    floor_acoustic_zone_id,
)
from .client import ClientConnection
from .delivery import Delivery
from .incline_service import (
    InclineError,
    InclineService,
    InclineStep,
    NoInclineInDirection,
)
from .motion_audio import landing_sounds
from .movement import resolve_walk_step, turn_facing
from .packet_handlers import PacketHandlers
from .platform_exits import can_step_to_platform, incline_entry_for_step
from .platform_service import PlatformService
from .protocol_models.audio import WorldSoundPacket
from .protocol_models.player import (
    BroadcastPositionPacket,
    BroadcastTeleportCompletePacket,
    ClimbPacket,
    ClimbRefusedPacket,
    MovementPolicyPacket,
    MovePacket,
    TurnPacket,
)
from .protocol_models.spaces import Travelator, WallMove, WallStructure
from .runtime_tasks import RuntimeTasks
from .sound_library import SoundLibrary
from .sound_sources import SoundSourceError
from .structure_service import StructureService
from .travelator_service import TravelatorService
from .world_gate import WorldMutationGate

LOGGER = logging.getLogger("chgrid.server")
PACKET_LOGGER = logging.getLogger("chgrid.server.packet")

MOVEMENT_TICK_MS = 200
MOVEMENT_MAX_STEPS_PER_TICK = 1


def movement_jitter_ms(interval_ms: int) -> int:
    """Return how early a step may arrive and still count, for transport jitter."""
    return min(40, interval_ms // 5)


ClimbDirection = Literal["up", "down"]
Origin = tuple[int, int, int]


@dataclass(frozen=True)
class Motion:
    """What drives one step and what surface carries it.

    ``driver`` is ``"player"`` for a requested step, which spends the walking
    budget, or ``"belt"`` for an automatic push, which the travelator runtime
    paces. ``incline`` is set when the step follows an incline rather than flat
    ground. An inclined travelator is a belt-driven step with an incline.
    ``arriving`` marks the end of a player's timed climb.
    """

    driver: Literal["player", "belt"] = "player"
    incline: InclineStep | None = None
    belt_id: str | None = None
    arriving: bool = False

    @property
    def automatic(self) -> bool:
        """Return whether the world, not the player, moves this step."""
        return self.driver == "belt"


WALK = Motion()


@dataclass(frozen=True)
class MovementServices:
    """World geometry and the session effects a committed step causes."""

    delivery: Delivery
    platform_service: PlatformService
    incline_service: InclineService
    structure_service: StructureService
    travelator_service: TravelatorService
    sound_library: SoundLibrary
    tasks: RuntimeTasks
    gate: WorldMutationGate
    now_ms: Callable[[], int]
    is_live: Callable[[ClientConnection], bool]
    is_teleporting: Callable[[ClientConnection], bool]
    persist_position: Callable[..., None]
    observe_travelator: Callable[[ClientConnection, int], bool]
    sync_carried: Callable[[ClientConnection], Awaitable[None]]


@dataclass
class MovementRuntime:
    """Apply every step against current geometry, cadence and session state."""

    services: MovementServices
    tick_ms: int = MOVEMENT_TICK_MS
    max_steps_per_tick: int = MOVEMENT_MAX_STEPS_PER_TICK
    sleep: Callable[[float], Awaitable[None]] = field(init=False)

    def __post_init__(self) -> None:
        self.sleep = self.services.tasks.sleep

    # The geometry helpers read these through ``WorldSurfaces``.
    @property
    def platform_service(self) -> PlatformService:
        return self.services.platform_service

    @property
    def incline_service(self) -> InclineService:
        return self.services.incline_service

    @property
    def structure_service(self) -> StructureService:
        return self.services.structure_service

    @property
    def travelator_service(self) -> TravelatorService:
        return self.services.travelator_service

    def register(self, handlers: PacketHandlers) -> None:
        """Declare the movement requests a player can send."""
        handlers.register(MovePacket, self._move, owner="movement")
        handlers.register(TurnPacket, self._turn, owner="movement")
        handlers.register(ClimbPacket, self._climb_request, owner="movement")

    async def _move(self, client: ClientConnection, packet: MovePacket) -> None:
        dx, dy = resolve_walk_step(
            packet.dx, packet.dy, client.facing_deg, packet.relativeToFacing
        )
        await self.step(client, dx, dy)

    async def _climb_request(
        self, client: ClientConnection, packet: ClimbPacket
    ) -> None:
        await self.climb(client, packet.direction)

    async def _turn(self, client: ClientConnection, packet: TurnPacket) -> None:
        """Turn in place by one canonical 45-degree increment."""
        delivery = self.services.delivery
        if self.services.is_teleporting(client):
            await delivery.send(client, client_position_packet(client))
            return
        client.facing_deg = turn_facing(client.facing_deg, packet.direction)
        self.services.persist_position(client, force=True)
        position = client_position_packet(client)
        await delivery.send(client, position)
        await delivery.broadcast(position, exclude=client)

    # Cadence

    def policy(self, client: ClientConnection) -> MovementPolicyPacket:
        """Resolve walking and each climbing direction against current surfaces."""
        platform = self.platform_service.platform_at(client.x, client.y, client.z)
        walk_ms = platform.travelTimeMs if platform is not None else self.tick_ms
        durations = []
        directions: tuple[ClimbDirection, ...] = ("up", "down")
        for direction in directions:
            try:
                step = self.incline_service.climb_plan(client, direction)
                durations.append(step.incline.travelTimeMs)
            except InclineError:
                durations.append(walk_ms)
        return MovementPolicyPacket(
            walkMs=walk_ms, climbUpMs=durations[0], climbDownMs=durations[1]
        )

    def project_policy(
        self, client: ClientConnection, event: object
    ) -> MovementPolicyPacket | None:
        """Refresh held-key timing after the player's surface or its settings change."""
        if not client.authenticated:
            return None
        if (
            isinstance(
                event, (BroadcastPositionPacket, BroadcastTeleportCompletePacket)
            )
            and event.id != client.id
        ):
            return None
        policy = self.policy(client)
        snapshot = (policy.walkMs, policy.climbUpMs, policy.climbDownMs)
        if snapshot == client.projected_movement_policy:
            return None
        client.projected_movement_policy = snapshot
        return policy

    def consume_budget(
        self,
        client: ClientConnection,
        now_ms: int,
        requested_delta: int,
        interval_ms: int,
        *,
        timed_traversal: bool = False,
    ) -> bool:
        """Limit accepted steps to the surface cadence with a bounded burst budget."""
        deadline = client.next_movement_at_ms
        if client.last_movement_at_ms is not None and not timed_traversal:
            deadline = max(deadline, client.last_movement_at_ms + interval_ms)
        # Keep a small allowance for transport jitter while retaining the
        # accumulated deadline, so early packets cannot increase sustained speed.
        jitter_ms = movement_jitter_ms(interval_ms)
        tolerance = (
            interval_ms * (self.max_steps_per_tick - requested_delta) + jitter_ms
        )
        if now_ms + tolerance < deadline:
            return False
        client.next_movement_at_ms = (
            max(now_ms, deadline) + interval_ms * requested_delta
        )
        client.last_movement_at_ms = now_ms
        client.last_movement_interval_ms = interval_ms
        return True

    def _new_contact(
        self,
        client: ClientConnection,
        contact: tuple[str, int, int],
        *,
        interval_ms: int | None = None,
    ) -> bool:
        """Play contact once while a direction is held, or again after a pause."""
        now = self.services.now_ms()
        if interval_ms is None:
            interval_ms = (
                client.projected_movement_policy[0]
                if client.projected_movement_policy is not None
                else self.policy(client).walkMs
            )
        contact_interval_ms = max(interval_ms, client.last_movement_interval_ms)
        changed = (
            client.blocked_walk_contact != contact
            or now - client.blocked_walk_at_ms > contact_interval_ms * 2
        )
        client.blocked_walk_contact = contact
        client.blocked_walk_at_ms = now
        return changed

    # Climbing

    async def climb(self, client: ClientConnection, direction: ClimbDirection) -> None:
        """Step along the incline a Page key asks for, or say why there is none.

        A refusal is spoken once per square and reason while the key is held.
        A held key that just landed at the end of a flight stays quiet; a fresh
        press explains.
        """
        if client.climb_task is not None:
            # Preserve one held-key repeat arriving just ahead of the landing.
            if (
                self.services.now_ms()
                >= client.next_movement_at_ms
                - movement_jitter_ms(client.last_movement_interval_ms)
            ):
                client.climb_repeat = direction
            return
        if self.services.is_teleporting(client) or client.elevator_id is not None:
            await self.services.delivery.send(client, client_position_packet(client))
            return
        policy = client.projected_movement_policy
        if policy is None:
            current = self.policy(client)
            interval_ms = (
                current.climbUpMs if direction == "up" else current.climbDownMs
            )
        else:
            interval_ms = policy[1 if direction == "up" else 2]
        try:
            step = self.incline_service.climb_plan(client, direction)
        except NoInclineInDirection:
            return
        except InclineError as exc:
            if self._new_contact(
                client, (str(exc), client.x, client.y), interval_ms=interval_ms
            ):
                await self.services.delivery.send(
                    client, ClimbRefusedPacket(message=str(exc))
                )
            return
        x, y = step.incline.xy_at(step.target)
        await self.step(client, x - client.x, y - client.y, Motion(incline=step))

    async def _finish_climb(
        self,
        client: ClientConnection,
        step: InclineStep,
        origin: tuple[int, int, int, str | None, int | None],
        generation: int,
    ) -> None:
        """Complete one timed step only if its rider and geometry still match."""
        try:
            await self.sleep(step.incline.travelTimeMs / 1000)
            async with self.services.gate.operation():
                current = self.incline_service.inclines.get(step.incline.id)
                if (
                    not self.services.is_live(client)
                    or client.revoked
                    or not client.world_ready
                    or generation != client.motion_generation
                    or (
                        client.x,
                        client.y,
                        client.z,
                        client.incline_id,
                        client.incline_progress,
                    )
                    != origin
                    or current is None
                    or current.geometry() != step.incline.geometry()
                    or client.elevator_id is not None
                    or self.services.is_teleporting(client)
                ):
                    return
                if client.incline_id is None and not self.platform_service.contains(
                    client.x, client.y, client.z
                ):
                    return
                direction: ClimbDirection = (
                    "up" if step.target > step.origin else "down"
                )
                if current.entryEnds != step.incline.entryEnds:
                    try:
                        accepted = self.incline_service.climb_plan(client, direction)
                    except InclineError as exc:
                        await self.services.delivery.send(
                            client, ClimbRefusedPacket(message=str(exc))
                        )
                        return
                    if accepted.incline.id != current.id:
                        await self.services.delivery.send(
                            client,
                            ClimbRefusedPacket(
                                message="This incline entrance has changed."
                            ),
                        )
                        return
                x, y = step.incline.xy_at(step.target)
                await self.step(
                    client,
                    x - client.x,
                    y - client.y,
                    Motion(
                        incline=InclineStep(current, step.origin, step.target),
                        arriving=True,
                    ),
                )
                if client.incline_id is None:
                    try:
                        self.incline_service.climb_plan(client, direction)
                    except InclineError as exc:
                        self._new_contact(
                            client,
                            (str(exc), client.x, client.y),
                            interval_ms=step.incline.travelTimeMs,
                        )
                repeat = client.climb_repeat
                client.climb_task = None
                client.climb_repeat = None
                if repeat is not None:
                    await self.climb(client, repeat)
        except Exception:
            LOGGER.exception("climb completion failed for client %s", client.id)
        finally:
            if client.climb_task is asyncio.current_task():
                client.climb_task = None
                client.climb_repeat = None

    # Travelators

    async def advance_travelator(
        self, client: ClientConnection, belt: Travelator
    ) -> None:
        """Push one rider without consuming the independent manual walking budget."""
        dx, dy = belt.direction
        await self.step(client, dx, dy, Motion(driver="belt", belt_id=belt.id))

    async def publish_boarding(self, client: ClientConnection) -> None:
        """Publish boarding changes even when a blocked rider has not moved."""
        audio = landing_sounds(
            self, client, (client.x, client.y, client.z), walking=False, boarded=True
        )
        await self.services.delivery.broadcast(client_position_packet(client))
        for sound in audio:
            await self.services.delivery.broadcast(sound)

    async def publish_landing(
        self,
        client: ClientConnection,
        origin: Origin,
        *,
        walking: bool = False,
        boarded: bool = False,
    ) -> None:
        """Deliver the same landing and boarding recordings to every listener."""
        for packet in landing_sounds(
            self, client, origin, walking=walking, boarded=boarded
        ):
            await self.services.delivery.broadcast(packet)

    # The shared step

    async def step(
        self, client: ClientConnection, dx: int, dy: int, motion: Motion = WALK
    ) -> None:
        """Validate and publish one step of any motion through the same rules."""
        services = self.services
        delivery = services.delivery
        incline_step = motion.incline
        if (dx == 0 and dy == 0 and incline_step is None) or (
            client.climb_task is not None
            and not motion.arriving
            and not motion.automatic
        ):
            return
        next_x, next_y = client.x + dx, client.y + dy
        if services.is_teleporting(client) or client.elevator_id is not None:
            await delivery.send(client, client_position_packet(client))
            return
        entering = None
        wall_moves: list[WallMove]
        if incline_step is None:
            next_z = client.z
            wall_moves = [(client.x, client.y, next_x, next_y, client.z)]
            entering = (
                incline_entry_for_step(self, client, dx, dy)
                if not motion.automatic
                else None
            )
            supported = entering is not None or (
                (not motion.automatic or self.incline_service.position(client) is None)
                and can_step_to_platform(self, client, dx, dy)
            )
        else:
            incline, target = incline_step.incline, incline_step.target
            supported = True
            next_z = incline.z_at(target)
            wall_moves = self.structure_service.incline_wall_moves(
                incline, incline_step.origin, target
            )
        if not supported:
            contact = ("platform-edge", dx, dy)
            if motion.automatic:
                if client.blocked_travelator_contact != contact:
                    client.blocked_travelator_contact = contact
                    await self._edge_contact(client)
                return
            if self._new_contact(client, contact):
                await self._edge_contact(client)
            PACKET_LOGGER.warning(
                "unsupported step ignored id=%s x=%d y=%d z=%d on_incline=%s",
                client.id,
                next_x,
                next_y,
                client.z,
                incline_step.incline.id if incline_step is not None else None,
            )
            await delivery.send(client, client_position_packet(client))
            return
        now_ms = services.now_ms()
        requested_delta = 1 if incline_step is not None else max(abs(dx), abs(dy))
        platform = self.platform_service.platform_at(client.x, client.y, client.z)
        interval_ms = (
            incline_step.incline.travelTimeMs
            if incline_step is not None
            else platform.travelTimeMs
            if platform is not None
            else self.tick_ms
        )
        if not (
            motion.arriving
            or motion.automatic
            or self.consume_budget(
                client,
                now_ms,
                requested_delta,
                interval_ms,
                timed_traversal=incline_step is not None,
            )
        ):
            PACKET_LOGGER.warning(
                "position rate limit ignored id=%s from=%d,%d to=%d,%d interval_ms=%d",
                client.id,
                client.x,
                client.y,
                next_x,
                next_y,
                interval_ms,
            )
            await delivery.send(client, client_position_packet(client))
            return
        structures = self.structure_service
        # One contact per wall, at the first elevation the movement meets it.
        crossed_walls: dict[str, tuple[WallStructure, float]] = {}
        for x, y, nx, ny, crossing_z in wall_moves:
            for crossed in structures.walls_crossed_for_move(
                x=x, y=y, z=crossing_z, next_x=nx, next_y=ny
            ):
                if crossed.contactSound:
                    crossed_walls.setdefault(crossed.id, (crossed, crossing_z))
        blocking = next(
            (
                (met, crossing_z)
                for x, y, nx, ny, crossing_z in wall_moves
                if (
                    met := structures.blocking_wall_for_move(
                        x=x, y=y, z=crossing_z, next_x=nx, next_y=ny
                    )
                )
                is not None
            ),
            None,
        )
        if blocking is not None:
            blocking_wall, contact_z = blocking
            contact = (blocking_wall.id, dx, dy)
            if motion.automatic and client.blocked_travelator_contact == contact:
                return
            client.blocked_travelator_contact = contact if motion.automatic else None
            if self._new_contact(client, contact):
                await self._wall_contact(blocking_wall, client, contact_z)
            await delivery.send(client, client_position_packet(client))
            return
        client.blocked_travelator_contact = None
        client.blocked_walk_contact = None
        origin = (client.x, client.y, client.z)
        if incline_step is not None and not motion.arriving and not motion.automatic:
            # A player's climb lands after the incline's travel time.
            client.climb_task = services.tasks.spawn(
                ("climb", client.id),
                self._finish_climb(
                    client,
                    incline_step,
                    (*origin, client.incline_id, client.incline_progress),
                    client.motion_generation,
                ),
            )
            return
        moved = incline_step is not None or origin != (next_x, next_y, next_z)
        client.x = next_x
        client.y = next_y
        client.z = next_z
        landed = (
            incline_step is not None
            and incline_step.target in (0, incline_step.incline.travelSteps)
            and incline_step.incline.is_whole_step(incline_step.target)
            and self.platform_service.contains(next_x, next_y, next_z)
        )
        client.incline_progress = (
            incline_step.target if incline_step is not None and not landed else None
        )
        client.incline_id = (
            incline_step.incline.id if incline_step is not None and not landed else None
        )
        if entering is not None:
            client.incline_id, client.incline_progress = entering[0].id, entering[1]
        client.landed_from_incline_id = (
            incline_step.incline.id if incline_step is not None and landed else None
        )
        client.arrival_crossed_doors = structures.doors_crossed_for_moves(wall_moves)
        client.last_position_update_ms = now_ms
        services.persist_position(client)
        boarded = services.observe_travelator(client, now_ms)
        position_packet = client_position_packet(client)
        position_packet.travelatorId = motion.belt_id
        if moved:
            position_packet.movement = "travelator" if motion.automatic else "walk"
        movement_audio = landing_sounds(
            self,
            client,
            origin,
            walking=not motion.automatic,
            boarded=boarded,
            climbed=incline_step is not None,
        )
        delivery.prepare(position_packet)
        # Keep the scheduling boundary while sharing one fanout with actor feedback.
        await asyncio.create_task(
            delivery.broadcast(position_packet, following=movement_audio)
        )
        for crossed_wall, crossed_z in crossed_walls.values():
            await self._wall_contact(crossed_wall, client, crossed_z)
        await services.sync_carried(client)

    async def _edge_contact(self, client: ClientConnection) -> None:
        """Play the shared contact sound for a step past a platform or incline edge."""
        x, y, z = self.incline_service.spatial_position(client)
        await self.services.delivery.broadcast(
            WorldSoundPacket(
                type="world_sound",
                sound="/sounds/wall.ogg",
                x=x,
                y=y,
                z=z,
                acousticZoneId=client_acoustic_zone_id(client),
            )
        )

    async def _wall_contact(
        self, wall: WallStructure, mover: ClientConnection, contact_z: float
    ) -> None:
        """Play a wall's contact sound for the mover and where it was met for others.

        On an incline the crossing can be far below or above the mover, so the
        mover hears it at their own position while listeners hear it at the
        elevation where the movement met the wall.
        """
        reference = wall.contactSound.strip()
        if reference.startswith("sound:"):
            try:
                sound, library_gain = self.services.sound_library.resolve_one_shot(
                    reference
                )
            except SoundSourceError:
                return
        else:
            sound, library_gain = reference, None
        if not sound:
            return
        gain = 1.0 if library_gain is None else library_gain
        delivery = self.services.delivery
        x, y, z = self.incline_service.spatial_position(mover)
        await delivery.send(
            mover,
            WorldSoundPacket(
                type="world_sound",
                sound=sound,
                x=x,
                y=y,
                z=z,
                acousticZoneId=client_acoustic_zone_id(mover),
                gain=gain,
            ),
        )
        # A long climb step can meet a wall several squares from the mover.
        # Place the sound in the adjacent cell on the mover's side.
        contact_x, contact_y = x, y
        if wall.orientation == "vertical":
            contact_x = adjacent_wall_cell(wall.startX, x)
        else:
            contact_y = adjacent_wall_cell(wall.startY, y)
        await delivery.broadcast(
            WorldSoundPacket(
                type="world_sound",
                sound=sound,
                x=contact_x,
                y=contact_y,
                z=contact_z,
                acousticZoneId=floor_acoustic_zone_id(floor(contact_z)),
                gain=gain,
            ),
            exclude=mover,
        )
