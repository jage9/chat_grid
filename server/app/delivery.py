"""Deliver packet objects to individual clients or a shared client roster."""

from __future__ import annotations

import asyncio
import json
import logging
import inspect
from collections.abc import Awaitable, Coroutine, Iterable, Sequence
from typing import Callable, Protocol, TypeVar

from pydantic import BaseModel
from pydantic_core import PydanticSerializationError
from websockets.asyncio.server import ServerConnection

from .client import ClientConnection
from .protocol_models.session import AuthResultPacket, SessionReplacedPacket

LOGGER = logging.getLogger(__name__)
T = TypeVar("T")


class Transport(Protocol):
    """Adapter that delivers one packet object to one client."""

    async def deliver(self, client: ClientConnection, packet: object) -> bool:
        """Return whether the packet was written to the given client."""
        ...


class WebsocketTransport:
    """Serialize packets to websockets while isolating per-client failures."""

    def __init__(self, send_timeout_seconds: float = 5.0) -> None:
        """Set how long one send may wait for a client to accept data."""

        self.send_timeout_seconds = send_timeout_seconds

    async def deliver(self, client: ClientConnection, packet: object) -> bool:
        """Send JSON and report whether the socket write completed.

        A send that cannot finish within the timeout means the client has
        stopped reading. Its connection is aborted so that broadcasts, which
        wait for every recipient, keep flowing to everyone else.
        """

        if client.websocket is None:
            LOGGER.debug("send skipped: client %s has no websocket", client.id)
            return False
        try:
            if isinstance(packet, BaseModel):
                try:
                    encoded = packet.model_dump_json(exclude_none=True)
                except PydanticSerializationError:
                    # JSON can escape isolated surrogates accepted in user text.
                    encoded = json.dumps(
                        packet.model_dump(exclude_none=True), separators=(",", ":")
                    )
            else:
                encoded = json.dumps(packet, separators=(",", ":"))
            async with asyncio.timeout(self.send_timeout_seconds):
                await client.websocket.send(encoded)
            return True
        except TimeoutError:
            LOGGER.warning("send timed out; dropping stalled client %s", client.id)
            client.websocket.transport.abort()
        except Exception as exc:
            LOGGER.debug("send failure: %s", exc)
        return False


class RecordingTransport:
    """Record typed packet objects by recipient id and delivery order."""

    def __init__(self) -> None:
        """Start with no recorded deliveries."""

        self._packets: dict[str, list[object]] = {}
        self._deliveries: list[tuple[ClientConnection, object]] = []

    async def deliver(self, client: ClientConnection, packet: object) -> bool:
        """Record the packet as a successful write to the given client."""

        self._packets.setdefault(client.id, []).append(packet)
        self._deliveries.append((client, packet))
        return True

    def packets_to(self, client: ClientConnection) -> list[object]:
        """Return the client's packets in delivery order."""

        return list(self._packets.get(client.id, []))

    def packets_of_type(
        self, client: ClientConnection, packet_type: type[T]
    ) -> list[T]:
        """Return the client's packets matching the requested type in order."""

        return [
            packet
            for packet in self.packets_to(client)
            if isinstance(packet, packet_type)
        ]

    def last_packet_of_type(self, client: ClientConnection, packet_type: type[T]) -> T:
        """Return the last matching packet, asserting that one was delivered."""

        packets = self.packets_of_type(client, packet_type)
        if not packets:
            raise AssertionError("No packet of the requested type was delivered.")
        return packets[-1]

    def all_deliveries(self) -> list[tuple[ClientConnection, object]]:
        """Return recipient and packet pairs in delivery order."""

        return list(self._deliveries)

    def clear(self) -> None:
        """Discard all recipient and delivery records."""

        self._packets.clear()
        self._deliveries.clear()


class Delivery:
    """Send and broadcast through a transport using a shared roster reference."""

    def __init__(
        self,
        transport: Transport,
        roster: dict[ServerConnection, ClientConnection],
    ) -> None:
        """Bind a transport and the server-owned mutable roster."""

        self.transport = transport
        self.roster = roster
        self.pending_admissions: dict[ServerConnection, ClientConnection] = {}
        self.committed_observer: Callable[[object], Awaitable[None]] | None = None
        self.prepare_projection: Callable[[object], None] | None = None
        self._ordered_projections: dict[
            type, list[Callable[[ClientConnection, object], object | None]]
        ] = {}
        self._projections: dict[
            type,
            list[
                Callable[
                    [ClientConnection, object], object | Awaitable[object | None] | None
                ]
            ],
        ] = {}
        self._transforms: dict[
            type,
            tuple[
                Callable[[ClientConnection, object], object | None],
                Callable[[ClientConnection, object, bool], None] | None,
            ],
        ] = {}
        self._recipient_selectors: dict[
            type, Callable[[object], Iterable[ClientConnection]]
        ] = {}

    def register_transform(
        self,
        packet_types: tuple[type, ...],
        transform: Callable[[ClientConnection, object], object | None],
        on_result: Callable[[ClientConnection, object, bool], None] | None = None,
        *,
        recipients: Callable[[object], Iterable[ClientConnection]] | None = None,
    ) -> None:
        """Decorate an event, optionally preselecting its broadcast recipients.

        Selection reserves work; the transform still authorizes the eventual write.
        Targeted sends retain their explicit recipient.
        """
        for packet_type in packet_types:
            if packet_type in self._transforms:
                raise ValueError("A packet type already has an outgoing transform.")
            self._transforms[packet_type] = transform, on_result
            if recipients is not None:
                self._recipient_selectors[packet_type] = recipients

    def register_projection(
        self,
        packet_types: tuple[type, ...],
        projector: Callable[
            [ClientConnection, object], object | Awaitable[object | None] | None
        ],
    ) -> None:
        """Attach recipient-specific follow-up state to explicitly selected events."""
        for packet_type in packet_types:
            self._projections.setdefault(packet_type, []).append(projector)

    def register_ordered_projection(
        self,
        packet_types: tuple[type, ...],
        projector: Callable[[ClientConnection, object], object | None],
    ) -> None:
        """Project state under the same ordered write as its triggering packet."""
        for packet_type in packet_types:
            self._ordered_projections.setdefault(packet_type, []).append(projector)

    async def send(self, client: ClientConnection, packet: object) -> None:
        """Deliver one packet, including to clients outside the roster."""

        await self.try_send(client, packet)

    async def send_ordered(
        self, client: ClientConnection, packets: Sequence[object]
    ) -> None:
        """Deliver successive packets without waiting on other recipients."""
        for packet in packets:
            self.prepare(packet)
        await asyncio.create_task(self._queued_write(client, packets))

    def _queued_write(
        self, client: ClientConnection, packets: Sequence[object]
    ) -> Coroutine[None, None, bool]:
        barrier = client.admission_barrier
        roster_member = (
            barrier is not None or self.roster.get(client.websocket) is client
        )
        return self._send_ordered(client, packets, barrier, roster_member)

    async def _send_ordered(
        self,
        client: ClientConnection,
        packets: Sequence[object],
        barrier: asyncio.Event | None,
        roster_member: bool,
    ) -> bool:
        written = []
        completed = False
        async with client.delivery_lock:
            if barrier is not None:
                await barrier.wait()
            for packet in packets:
                if (
                    barrier is not None
                    and not client.world_ready
                    and not isinstance(packet, SessionReplacedPacket)
                ):
                    break
                if not self._eligible(client, packet, roster_member):
                    break
                delivered = await self._write(client, packet)
                if delivered is False:
                    break
                if delivered is None:
                    continue
                written.append(packet)
                await self._project_ordered(client, packet, roster_member)
            else:
                completed = True
        # Runtime lifecycle projections may themselves send or broadcast packets.
        for packet in written:
            if self._eligible(client, packet, roster_member):
                await self._project(client, packet, roster_member)
        return completed

    async def try_send(self, client: ClientConnection, packet: object) -> bool:
        """Report whether a packet was handled, including intentional suppression."""
        self.prepare(packet)
        return await asyncio.create_task(self._queued_write(client, (packet,)))

    def _eligible(
        self, client: ClientConnection, packet: object, roster_member: bool
    ) -> bool:
        if isinstance(packet, SessionReplacedPacket):
            return True
        if client.session_replaced:
            return False
        if isinstance(packet, AuthResultPacket) and not packet.ok:
            return True
        return not client.revoked and (
            not roster_member or self.roster.get(client.websocket) is client
        )

    async def _write(self, client: ClientConnection, packet: object) -> bool | None:
        transform = self._transforms.get(type(packet))
        outgoing = transform[0](client, packet) if transform is not None else packet
        if outgoing is None:
            return None
        delivered = False
        try:
            delivered = await self.transport.deliver(client, outgoing)
        finally:
            if transform is not None and transform[1] is not None:
                transform[1](client, outgoing, delivered)
        return delivered

    async def admit(self, client: ClientConnection, packet: object) -> bool:
        """Write the reserved first snapshot before releasing this recipient's updates.

        The snapshot and its ordered projections precede queued writes.
        Runtime lifecycle projections may send after the barrier is released.
        """
        barrier = client.admission_barrier
        if barrier is None:
            raise RuntimeError("Reserve admission before delivering its snapshot.")
        self.prepare(packet)
        delivered = False
        try:
            if not client.revoked and not client.session_replaced:
                delivered = await self.transport.deliver(client, packet)
        finally:
            client.world_ready = delivered and not client.revoked
            try:
                if client.world_ready:
                    self.roster[client.websocket] = client
                    await self._project_ordered(client, packet, True)
            finally:
                self.pending_admissions.pop(client.websocket, None)
                client.admission_barrier = None
                barrier.set()
        if delivered and client.world_ready:
            await self._project(client, packet, True)
        return delivered and client.world_ready

    async def _project_ordered(
        self, client: ClientConnection, packet: object, roster_member: bool
    ) -> None:
        for projector in self._ordered_projections.get(type(packet), ()):
            if not self._eligible(client, packet, roster_member):
                break
            projected = projector(client, packet)
            if projected is not None and self._eligible(
                client, projected, roster_member
            ):
                await self.transport.deliver(client, projected)

    async def _project(
        self, client: ClientConnection, packet: object, roster_member: bool
    ) -> None:
        for projector in tuple(self._projections.get(type(packet), ())):
            projected = projector(client, packet)
            if inspect.isawaitable(projected):
                projected = await projected
            if projected is not None:
                async with client.delivery_lock:
                    if self._eligible(client, projected, roster_member):
                        await self.transport.deliver(client, projected)

    def prepare(self, packet: object) -> None:
        """Commit canonical projections synchronously before publication can yield."""
        if self.prepare_projection is not None:
            self.prepare_projection(packet)

    async def broadcast(
        self,
        packet: object,
        exclude: ClientConnection | None = None,
        *,
        following: Sequence[object] = (),
    ) -> None:
        """Deliver concurrently while preserving this packet order per recipient."""
        self.prepare(packet)
        for next_packet in following:
            self.prepare(next_packet)
        packets = (packet, *following)
        batches: Iterable[tuple[ClientConnection, Sequence[object]]]
        if not any(type(outgoing) in self._recipient_selectors for outgoing in packets):
            # Keep ordinary broadcasts on the shared-packet path.
            roster = (
                *self.roster.values(),
                *(
                    client
                    for socket, client in self.pending_admissions.items()
                    if self.roster.get(socket) is not client
                ),
            )
            batches = ((client, packets) for client in roster if client is not exclude)
        else:
            selected: dict[int, tuple[ClientConnection, list[object]]] = {}
            roster = None
            for outgoing in packets:
                selector = self._recipient_selectors.get(type(outgoing))
                recipients: Iterable[ClientConnection]
                if selector is None:
                    if roster is None:
                        roster = (
                            *self.roster.values(),
                            *self.pending_admissions.values(),
                        )
                    recipients = roster
                else:
                    recipients = selector(outgoing)
                seen: set[int] = set()
                for client in recipients:
                    identity = id(client)
                    if client is exclude or identity in seen:
                        continue
                    seen.add(identity)
                    if selector is not None and (
                        self.roster.get(client.websocket) is not client
                        and self.pending_admissions.get(client.websocket) is not client
                    ):
                        continue
                    if identity not in selected:
                        selected[identity] = client, []
                    selected[identity][1].append(outgoing)
            batches = selected.values()
        async with asyncio.TaskGroup() as writers:
            for client, batch in batches:
                writers.create_task(self._queued_write(client, batch))
            await self._observe(packet)

    async def _observe(self, packet: object) -> None:
        if self.committed_observer is not None:
            try:
                await self.committed_observer(packet)
            except Exception:
                LOGGER.exception("committed world observer failed")
