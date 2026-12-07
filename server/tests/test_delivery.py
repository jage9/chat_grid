from __future__ import annotations

import asyncio
import json
from typing import cast

from websockets.asyncio.server import ServerConnection

from app.client import ClientConnection
from app.delivery import Delivery, RecordingTransport, WebsocketTransport
from app.models import AuthResultPacket, BroadcastChatMessagePacket, PongPacket


def _client(client_id: str) -> ClientConnection:
    return ClientConnection(
        websocket=cast(ServerConnection, object()),
        id=client_id,
        nickname=client_id,
        x=20,
        y=20,
        z=0,
    )


def test_broadcast_excludes_one_client() -> None:
    first, excluded, last = (_client(name) for name in ("first", "excluded", "last"))
    transport = RecordingTransport()
    roster: dict[ServerConnection, ClientConnection] = {}
    delivery = Delivery(transport, roster)
    roster.update({client.websocket: client for client in (first, excluded, last)})
    packet = PongPacket(type="pong", clientSentAt=123)

    asyncio.run(delivery.broadcast(packet, exclude=excluded))

    assert transport.packets_to(first) == [packet]
    assert transport.packets_to(excluded) == []
    assert transport.packets_to(last) == [packet]
    assert transport.all_deliveries() == [(first, packet), (last, packet)]
    assert transport.last_packet_of_type(first, PongPacket) is packet


def test_broadcast_with_empty_roster() -> None:
    transport = RecordingTransport()
    delivery = Delivery(transport, {})

    asyncio.run(delivery.broadcast(PongPacket(type="pong", clientSentAt=123)))

    assert transport.all_deliveries() == []


def test_typed_projections_compose_without_recursion_or_unrelated_callbacks() -> None:
    client = _client("builder")
    transport = RecordingTransport()
    delivery = Delivery(transport, {})
    calls = []
    event = PongPacket(type="pong", clientSentAt=1)
    follow_up = PongPacket(type="pong", clientSentAt=2)

    def project(recipient: ClientConnection, packet: object) -> object:
        calls.append((recipient.id, packet))
        return follow_up

    delivery.register_projection((PongPacket,), project)
    delivery.register_projection(
        (PongPacket,), lambda client, packet: {"type": "context", "id": client.id}
    )
    unrelated = BroadcastChatMessagePacket(type="chat_message", message="hello")
    asyncio.run(delivery.send(client, unrelated))
    assert calls == []
    asyncio.run(delivery.send(client, event))
    assert calls == [("builder", event)]
    assert transport.packets_to(client) == [
        unrelated,
        event,
        follow_up,
        {"type": "context", "id": "builder"},
    ]


def test_failed_deliveries_never_invoke_their_state_projection() -> None:
    class FailingTransport:
        async def deliver(self, client: ClientConnection, packet: object) -> bool:
            return False

    calls = []
    delivery = Delivery(FailingTransport(), {})
    delivery.register_projection(
        (PongPacket,), lambda client, packet: calls.append(packet)
    )
    assert not asyncio.run(
        delivery.try_send(_client("builder"), PongPacket(type="pong", clientSentAt=1))
    )
    assert calls == []


def test_send_to_client_outside_roster() -> None:
    client = _client("outside")
    transport = RecordingTransport()
    delivery = Delivery(transport, {})
    first = PongPacket(type="pong", clientSentAt=123)
    message = BroadcastChatMessagePacket(type="chat_message", message="hello")
    last = PongPacket(type="pong", clientSentAt=456)

    async def scenario() -> None:
        await delivery.send(client, first)
        await delivery.send(client, message)
        await delivery.send(client, last)

    asyncio.run(scenario())

    assert transport.packets_to(client) == [first, message, last]
    assert transport.packets_of_type(client, PongPacket) == [first, last]
    assert transport.last_packet_of_type(client, PongPacket) is last
    assert transport.all_deliveries() == [
        (client, first),
        (client, message),
        (client, last),
    ]
    transport.clear()
    assert transport.packets_to(client) == []
    assert transport.all_deliveries() == []


def test_websocket_transport_swallows_failures_and_serializes_packets() -> None:
    class FailingSocket:
        async def send(self, data: str) -> None:
            raise RuntimeError("socket closed")

    class RecordingSocket:
        def __init__(self) -> None:
            self.messages: list[str] = []

        async def send(self, data: str) -> None:
            self.messages.append(data)

    failing = _client("failing")
    failing.websocket = cast(ServerConnection, FailingSocket())
    missing = _client("missing")
    missing.websocket = cast(ServerConnection, None)
    successful = _client("successful")
    socket = RecordingSocket()
    successful.websocket = cast(ServerConnection, socket)
    delivery = Delivery(WebsocketTransport(), {})
    packet = BroadcastChatMessagePacket(type="chat_message", message="hello")
    raw_packet = {"type": "custom", "value": 42}

    async def scenario() -> None:
        assert await delivery.try_send(failing, packet) is False
        assert await delivery.try_send(missing, packet) is False
        assert await delivery.try_send(successful, packet) is True
        assert await delivery.try_send(successful, raw_packet) is True

    asyncio.run(scenario())

    assert socket.messages == [
        packet.model_dump_json(exclude_none=True),
        json.dumps(raw_packet, separators=(",", ":")),
    ]


def test_websocket_transport_preserves_unicode_and_escaped_surrogates() -> None:
    class Socket:
        async def send(self, data: str) -> None:
            data.encode("utf-8")
            messages.append(json.loads(data))

    messages: list[dict[str, object]] = []
    client = _client("text")
    client.websocket = cast(ServerConnection, Socket())
    transport = WebsocketTransport()

    async def scenario() -> None:
        for text in ("caf\u00e9 \U0001f642", chr(0xD800)):
            packet = BroadcastChatMessagePacket(type="chat_message", message=text)
            assert await transport.deliver(client, packet)
            assert messages[-1] == packet.model_dump(exclude_none=True)

    asyncio.run(scenario())


def test_suppressed_event_skips_write_and_projections_without_aborting_following() -> (
    None
):
    client = _client("listener")
    transport = RecordingTransport()
    delivery = Delivery(transport, {client.websocket: client})
    result = []
    projected = []
    first = PongPacket(type="pong", clientSentAt=1)
    last = BroadcastChatMessagePacket(type="chat_message", message="following")
    delivery.register_transform(
        (PongPacket,),
        lambda client, event: None,
        lambda *args: result.append(args),
    )
    delivery.register_ordered_projection(
        (PongPacket,), lambda client, event: projected.append(event)
    )
    delivery.register_projection(
        (PongPacket,), lambda client, event: projected.append(event)
    )

    async def scenario() -> None:
        await delivery.broadcast(first, following=(last,))
        assert await delivery.try_send(client, first)

    asyncio.run(scenario())
    assert transport.packets_to(client) == [last]
    assert projected == result == []


def test_stalled_client_is_dropped_so_broadcasts_keep_flowing() -> None:
    class StalledSocket:
        def __init__(self) -> None:
            self.transport = self
            self.aborted = False

        async def send(self, data: str) -> None:
            await asyncio.Event().wait()

        def abort(self) -> None:
            self.aborted = True

    class RecordingSocket:
        def __init__(self) -> None:
            self.messages: list[str] = []

        async def send(self, data: str) -> None:
            self.messages.append(data)

    stalled = _client("stalled")
    stalled_socket = StalledSocket()
    stalled.websocket = cast(ServerConnection, stalled_socket)
    healthy = _client("healthy")
    healthy_socket = RecordingSocket()
    healthy.websocket = cast(ServerConnection, healthy_socket)
    roster = {
        cast(ServerConnection, object()): stalled,
        cast(ServerConnection, object()): healthy,
    }
    delivery = Delivery(WebsocketTransport(send_timeout_seconds=0.05), roster)

    async def scenario() -> None:
        for message in ("one", "two"):
            await asyncio.wait_for(
                delivery.broadcast({"type": "custom", "message": message}),
                timeout=1,
            )

    asyncio.run(scenario())

    assert stalled_socket.aborted is True
    assert [json.loads(raw)["message"] for raw in healthy_socket.messages] == [
        "one",
        "two",
    ]


def test_async_projections_are_awaited_and_followups_do_not_reenter() -> None:
    client = _client("async")
    transport = RecordingTransport()
    delivery = Delivery(transport, {})
    calls = []

    async def project(actor, event):
        await asyncio.sleep(0)
        calls.append((actor, event))
        # Mutating registration while awaiting must not extend this event's iteration.
        delivery.register_projection(
            (PongPacket,), lambda *_: PongPacket(type="pong", clientSentAt=2)
        )
        return PongPacket(type="pong", clientSentAt=1)

    delivery.register_projection((PongPacket,), project)
    event = PongPacket(type="pong", clientSentAt=0)
    asyncio.run(delivery.send(client, event))
    assert len(calls) == 1
    assert [
        packet.clientSentAt for packet in transport.packets_of_type(client, PongPacket)
    ] == [0, 1]


def test_admission_releases_barrier_before_a_projection_sends() -> None:
    client = _client("joining")
    client.world_ready = True
    transport = RecordingTransport()
    delivery = Delivery(transport, {})

    async def project(actor, event):
        if event.clientSentAt == 0:
            await delivery.send(actor, PongPacket(type="pong", clientSentAt=1))
        return None

    delivery.register_projection((PongPacket,), project)

    async def admit():
        client.admission_barrier = asyncio.Event()
        async with asyncio.timeout(1):
            assert await delivery.admit(client, PongPacket(type="pong", clientSentAt=0))

    asyncio.run(admit())
    assert client.admission_barrier is None
    assert [
        packet.clientSentAt for packet in transport.packets_of_type(client, PongPacket)
    ] == [0, 1]


async def test_awaiting_an_observer_preserves_raw_and_ordered_projection_sequence():
    client = _client("listener")
    transport = RecordingTransport()
    delivery = Delivery(transport, {client.websocket: client})
    observing = asyncio.Event()
    finish = asyncio.Event()
    older, newer = (PongPacket(type="pong", clientSentAt=number) for number in (1, 2))

    async def observe(packet):
        if packet is older:
            observing.set()
            await finish.wait()

    delivery.committed_observer = observe
    delivery.register_ordered_projection(
        (PongPacket,), lambda _, packet: {"follows": packet.clientSentAt}
    )
    async with asyncio.timeout(2):
        pending = asyncio.create_task(delivery.broadcast(older))
        try:
            await observing.wait()
            await delivery.send(client, newer)
        finally:
            finish.set()
            await pending
    assert transport.packets_to(client) == [
        older,
        {"follows": 1},
        newer,
        {"follows": 2},
    ]


async def test_admission_queues_one_update_after_the_snapshot_projection():
    client = _client("joining")
    client.admission_barrier = asyncio.Event()
    projecting = asyncio.Event()
    resume = asyncio.Event()
    observed = asyncio.Event()
    snapshot = PongPacket(type="pong", clientSentAt=0)
    update = PongPacket(type="pong", clientSentAt=1)
    projection = {"initial": True}

    class DelayedProjectionTransport(RecordingTransport):
        async def deliver(self, recipient, packet):
            if packet is projection:
                projecting.set()
                await resume.wait()
            return await super().deliver(recipient, packet)

    transport = DelayedProjectionTransport()
    delivery = Delivery(transport, {})
    delivery.pending_admissions[client.websocket] = client
    delivery.register_ordered_projection(
        (PongPacket,), lambda _, packet: projection if packet is snapshot else None
    )

    async def observe(_packet):
        observed.set()

    delivery.committed_observer = observe
    async with asyncio.timeout(2):
        admitting = asyncio.create_task(delivery.admit(client, snapshot))
        await projecting.wait()
        fanout = asyncio.create_task(delivery.broadcast(update))
        try:
            await observed.wait()
            assert transport.packets_to(client) == [snapshot]
        finally:
            resume.set()
        assert await admitting
        await fanout

    assert transport.packets_to(client) == [snapshot, projection, update]


async def test_queued_writes_recheck_revocation_and_allow_terminal_auth_failure():
    client = _client("listener")
    waiting = asyncio.Event()
    resume = asyncio.Event()
    first, queued = (PongPacket(type="pong", clientSentAt=number) for number in (1, 2))

    class BlockedTransport(RecordingTransport):
        async def deliver(self, recipient, packet):
            if packet is first:
                waiting.set()
                await resume.wait()
            return await super().deliver(recipient, packet)

    transport = BlockedTransport()
    delivery = Delivery(transport, {client.websocket: client})
    delivery.register_ordered_projection((PongPacket,), lambda *_: {"stale": True})
    failure = AuthResultPacket(type="auth_result", ok=False, message="Account disabled")

    async with asyncio.timeout(2):
        pending = asyncio.create_task(delivery.broadcast(first))
        await waiting.wait()
        stale = asyncio.create_task(delivery.try_send(client, queued))
        await asyncio.sleep(0)
        client.revoked = True
        resume.set()
        assert not await stale
        await pending
        assert await delivery.try_send(client, failure)
    assert transport.packets_to(client) == [first, failure]
