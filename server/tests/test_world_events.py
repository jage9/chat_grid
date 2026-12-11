"""Committed event ordering, lifecycle scopes and indexed world membership."""

import json
import pytest

from app.acoustic_zones import client_position_packet
from app.models import (
    NamedRegion,
    RegionUpsertPacket,
    RegionRemovePacket,
    ItemRemovePacket,
)
from app.world_events import WorldEvent, WorldEvents, RuntimeSubscription
from app.world_restore import reconcile_world_restore

from .test_item_rules import usable_rules


async def test_observers_are_ordered_and_failure_or_release_cannot_skip_other_owners(
    caplog,
):
    events = WorldEvents()
    received = []

    async def first(event):
        received.append("first")
        events.release("removed")
        raise ValueError("observer broke")

    async def removed(event):
        received.append("removed")

    async def last(event):
        received.append("last")

    release = events.subscribe("first", ["movement"], first)
    events.subscribe("removed", ["movement"], removed)
    events.subscribe("last", ["movement"], last)
    await events.publish(WorldEvent("movement", "actor"))
    release()
    release()
    await events.publish(WorldEvent("movement", "actor"))
    assert received == ["first", "last", "last"]
    assert "observer broke" in caplog.text


async def test_recursive_event_is_rejected_without_skipping_other_observers(caplog):
    events = WorldEvents()
    received = []

    async def recursive(event):
        received.append("recursive")
        await events.publish(event)

    async def other(event):
        received.append("other")

    events.subscribe("recursive", ["movement"], recursive)
    events.subscribe("other", ["movement"], other)
    await events.publish(WorldEvent("movement", "actor"))
    assert received == ["recursive", "other"]
    assert "cyclic world event rejected" in caplog.text
    assert not events._active


async def test_membership_follows_commits_once_before_fanout_and_includes_boundaries(
    world,
):
    server = world.server
    actor = world.join("Actor", x=10, y=10)
    observer = world.join("Observer")
    received = []

    async def record(event):
        received.append((event.kind, event.entity_id, event.related_id))

    server.world_events.subscribe(
        "test", ["movement", "enter", "exit", "region_membership"], record
    )
    region = NamedRegion(
        id="room", name="Room", startZ=0, endZ=0, startX=10, startY=10, endX=11, endY=11
    )
    server.region_service.restore_state([region.model_dump()])
    await server.delivery.broadcast(
        RegionUpsertPacket(type="region_upsert", region=region)
    )
    await server.delivery.broadcast(client_position_packet(actor))
    assert received == [
        ("movement", actor.id, None),
        ("enter", actor.id, "room"),
        ("region_membership", actor.id, None),
    ]
    await server.delivery.broadcast(client_position_packet(actor))
    assert len(received) == 3
    actor.x, actor.y = 11, 11
    await server.delivery.broadcast(client_position_packet(actor))
    assert received[-1] == ("movement", actor.id, None)
    actor.x = 12
    await server.delivery.broadcast(client_position_packet(actor))
    assert received[-2:] == [
        ("exit", actor.id, "room"),
        ("region_membership", actor.id, None),
    ]
    # Zone-only changes count as movement even when integer coordinates match.
    actor.acoustic_enclosure_zone_id = "test-enclosure"
    await server.delivery.broadcast(client_position_packet(actor))
    assert received[-1] == ("movement", actor.id, None)
    assert observer.world_ready


async def test_region_edits_and_removal_refresh_current_memberships(world):
    server = world.server
    actor = world.join("Actor", x=10, y=10)
    await server.runtime_events.connected(actor)
    received = []

    async def record(event):
        received.append((event.kind, event.related_id))

    server.world_events.subscribe("test", ["enter", "exit"], record)
    region = NamedRegion(
        id="room", name="Room", startZ=0, endZ=0, startX=10, startY=10, endX=11, endY=11
    )
    server.region_service.restore_state([region.model_dump()])
    await server.delivery.broadcast(
        RegionUpsertPacket(type="region_upsert", region=region)
    )
    server.region_service.remove(region.id)
    await server.delivery.broadcast(
        RegionRemovePacket(type="region_remove", regionId=region.id)
    )
    assert received == [("enter", "room"), ("exit", "room")]
    assert not server.region_service.at_position(10, 10, 0)


async def test_restore_clears_once_then_keeps_corrected_position_baselines(world):
    server = world.server
    actor = world.join("Actor", x=10, y=10)
    region = NamedRegion(
        id="room", name="Room", startZ=0, endZ=0, startX=0, startY=0, endX=40, endY=40
    )
    server.region_service.restore_state([region.model_dump()])
    await server.delivery.broadcast(
        RegionUpsertPacket(type="region_upsert", region=region)
    )
    await server.runtime_events.connected(actor)
    received = []
    stale = []

    async def record(event):
        received.append(event.kind)

    async def old(event):
        stale.append(event.kind)

    server.world_events.subscribe("test", ["enter", "exit", "world_restored"], record)
    server.world_events.subscribe("item:old", ["world_restored"], old)
    server.world_events.subscribe("session:" + actor.id, ["world_restored"], old)
    # A position corrected during restore must remain the membership baseline.
    actor.x = -1000
    await reconcile_world_restore(server, {})
    await server.delivery.broadcast(client_position_packet(actor))
    assert received == ["world_restored"] and not stale
    actor.x = 41
    await server.delivery.broadcast(client_position_packet(actor))
    assert received[-1] == "exit"


@pytest.mark.parametrize("failure", ["teardown", "reconcile"])
async def test_failed_restore_recovers_movement_membership_and_proximity(
    world, monkeypatch, failure
):
    from app.acoustics import AcousticPoint

    server = world.server
    await server.item_runtime.start()
    server.door_runtime.start()
    server.travelator_runtime.start()
    actor = world.join("Actor", x=10, y=10)
    notifications = []

    async def record(event):
        notifications.append(event.kind)

    server.world_events.subscribe(
        "test", ["movement", "exit", "world_restored"], record
    )
    if failure == "teardown":
        shutdown = server.item_runtime.shutdown

        async def fail_shutdown():
            await shutdown()
            raise RuntimeError("teardown failed")

        monkeypatch.setattr(server.item_runtime, "shutdown", fail_shutdown)
    else:
        actor.x = -1000

        def fail_persist(*args, **kwargs):
            raise RuntimeError("reconcile failed")

        monkeypatch.setattr(server, "_persist_client_position", fail_persist)
    with pytest.raises(RuntimeError, match="failed"):
        await reconcile_world_restore(server, {})
    monkeypatch.undo()
    assert not server.runtime_events._restoring
    assert (
        server.item_runtime.running
        and server.door_runtime.running
        and server.travelator_runtime.running
    )
    assert "world_restored" not in notifications
    region = NamedRegion(
        id="room",
        name="Room",
        startZ=actor.z,
        endZ=actor.z,
        startX=actor.x,
        endX=actor.x,
        startY=actor.y,
        endY=actor.y,
    )
    server.region_service.restore_state([region.model_dump()])
    await server.delivery.broadcast(
        RegionUpsertPacket(type="region_upsert", region=region)
    )
    crossed = []

    async def receive(event):
        crossed.append(event.kind)

    source = AcousticPoint(actor.x + 1, actor.y, actor.z, "floor:0")
    server.proximity.watch(
        "item:trigger",
        "trigger",
        source_id="trigger",
        point=lambda: source,
        radius=0,
        callback=receive,
    )
    await server._handle_message(actor, json.dumps(dict(type="move", dx=1, dy=0)))
    assert notifications[-2:] == ["movement", "exit"]
    assert crossed == ["enter"]
    await server.item_runtime.shutdown()
    await server.door_runtime.stop()
    await server.travelator_runtime.stop()


async def test_item_scopes_are_retired_without_recipients_and_uses_only_after_acceptance(
    world,
):
    server = world.server
    actor = world.join("Actor")
    item = server.item_service.default_item(actor, "widget")
    item.params["rules"] = usable_rules(actor)
    server.item_service.add_item(item)
    received = []

    async def record(event):
        received.append(event.kind)

    server.world_events.subscribe("test", ["item_used", "item_removed"], record)
    actor.permissions = set()
    await server._handle_message(
        actor, json.dumps(dict(type="item_use", itemId=item.id))
    )
    assert not received
    actor.permissions = set(server.auth_service.list_all_permissions())
    await server._handle_message(
        actor, json.dumps(dict(type="item_use", itemId=item.id))
    )
    assert received == ["item_used"]
    stale = []

    async def old(event):
        stale.append(event)

    server.world_events.subscribe("item:" + item.id, ["item_removed"], old)
    server.clients.clear()
    await server.delivery.broadcast(
        ItemRemovePacket(type="item_remove", itemId=item.id)
    )
    assert received == ["item_used", "item_removed"] and not stale


async def test_registered_subscription_rebinds_once_and_releases_on_shutdown(world):
    received = []

    class Runtime:
        def event_subscriptions(self, services):
            return (RuntimeSubscription(("movement",), self.moved),)

        async def moved(self, event):
            received.append(event.entity_id)

        async def shutdown(self):
            pass

    server = world.server
    server.item_runtime.runtimes["widget"] = Runtime()
    server.item_runtime.bind_event_subscriptions()
    server.item_runtime.bind_event_subscriptions()
    await server.world_events.publish(WorldEvent("movement", "first"))
    await server.item_runtime.shutdown()
    await server.world_events.publish(WorldEvent("movement", "second"))
    assert received == ["first"]


async def test_disconnect_releases_session_and_final_exits_once(world):
    server = world.server
    actor = world.join("Actor", x=10, y=10)
    region = NamedRegion(
        id="room", name="Room", startZ=0, endZ=0, startX=10, startY=10, endX=11, endY=11
    )
    server.region_service.restore_state([region.model_dump()])
    await server.runtime_events.connected(actor)
    received, stale = [], []

    async def record(event):
        received.append(event.kind)

    async def old(event):
        stale.append(event.kind)

    server.world_events.subscribe("test", ["exit", "disconnected"], record)
    server.world_events.subscribe("session:" + actor.id, ["exit", "disconnected"], old)
    await server._disconnect_client(actor)
    await server._disconnect_client(actor)
    assert received == ["exit", "disconnected"] and not stale
    assert actor.id not in server.proximity._points


async def test_carried_source_and_handoff_follow_normal_movement_without_false_crossings(
    world,
    monkeypatch,
):
    from app.acoustics import AcousticPoint

    server = world.server
    carrier = world.join("Carrier", client_id="carrier")
    receiver = world.join("Receiver", client_id="receiver")
    observer = world.join("Observer", client_id="observer")
    for actor in (carrier, receiver, observer):
        await server.runtime_events.connected(actor)
    item = server.item_service.default_item(carrier, "widget")
    server.item_service.add_item(item)
    received = []

    async def crossed(event):
        received.append((event.kind, event.entity_id))

    server.proximity.watch(
        "item:" + item.id,
        "watch",
        source_id=item.id,
        point=lambda: AcousticPoint(*server.item_runtime.get_sound_source(item)),
        source_actor=lambda: item.carrierId,
        radius=0,
        callback=crossed,
    )

    now = server.item_service.now_ms()
    monkeypatch.setattr(server.item_service, "now_ms", lambda: now)

    async def send(actor, kind, **values):
        nonlocal now
        now += 1000
        await server._handle_message(actor, json.dumps(dict(type=kind, **values)))

    await send(carrier, "item_pickup", itemId=item.id)
    assert item.carrierId == carrier.id
    await send(carrier, "move", dx=1, dy=0)
    assert carrier.x == 21
    assert received == [("exit", "observer"), ("exit", "receiver")]
    await send(receiver, "move", dx=1, dy=0)
    assert received[-1] == ("enter", "receiver")
    await send(carrier, "item_hand", itemId=item.id, targetUserId=receiver.id)
    assert item.carrierId == receiver.id
    await send(carrier, "move", dx=1, dy=0)
    assert received[-1] == ("exit", "carrier")
    await send(receiver, "move", dx=1, dy=0)
    assert received[-1] == ("enter", "carrier")
    assert [kind for kind, actor in received if actor == receiver.id] == [
        "exit",
        "enter",
    ]
