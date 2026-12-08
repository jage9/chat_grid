"""Indexed proximity boundaries, source motion, resource ownership and failures."""

import pytest

from app.acoustics import AcousticPoint
from app.acoustic_zones import client_position_packet
from app.proximity import Proximity


def point(x=0, y=0, z=0):
    return AcousticPoint(x, y, z, "floor:0")


async def test_spherical_inclusive_boundary_and_sorted_exit_before_enter():
    proximity = Proximity()
    events = []

    async def receive(event):
        events.append((event.kind, event.entity_id, event.related_id))

    proximity.watch(
        "item:a", "a", source_id="a", point=lambda: point(), radius=5, callback=receive
    )
    proximity.watch(
        "item:b",
        "b",
        source_id="b",
        point=lambda: point(10),
        radius=4,
        callback=receive,
    )
    await proximity.move("actor", point(3, 4))
    await proximity.move("actor", point(5, 5))  # In bounding box, outside sphere.
    await proximity.move("actor", point(6))
    await proximity.move("actor", point(6))
    await proximity.remove_actor("actor")
    await proximity.remove_actor("actor")
    assert events == [
        ("enter", "actor", "a"),
        ("exit", "actor", "a"),
        ("enter", "actor", "b"),
        ("exit", "actor", "b"),
    ]
    assert not proximity._points and not proximity._members


async def test_watch_registration_silently_seeds_existing_occupants_then_crosses():
    proximity = Proximity()
    events = []

    async def receive(event):
        events.append(event.kind)

    await proximity.move("actor", point())
    proximity.watch(
        "session:actor",
        "watch",
        source_id="source",
        point=lambda: point(),
        radius=0,
        callback=receive,
    )
    await proximity.move("actor", point())
    assert not events
    await proximity.move("actor", point(1))
    await proximity.move("actor", point())
    assert events == ["exit", "enter"]


async def test_source_motion_removal_and_replacement_use_local_index(monkeypatch):
    proximity = Proximity()
    source = point()
    events = []

    async def receive(event):
        events.append((event.kind, event.entity_id))

    proximity.watch(
        "item:source",
        "watch",
        source_id="source",
        point=lambda: source,
        radius=1,
        callback=receive,
    )
    for index in range(1000):
        await proximity.move(str(index), point(index * 100))
    events.clear()
    checked = []
    evaluate = proximity._evaluate

    async def counted(actor, position, **kwargs):
        checked.append(actor)
        await evaluate(actor, position, **kwargs)

    monkeypatch.setattr(proximity, "_evaluate", counted)
    source = point(100)
    await proximity.refresh_source("source")
    assert checked == ["0", "1"]
    assert events == [("exit", "0"), ("enter", "1")]
    source = None
    await proximity.refresh_source("source")
    assert events[-1] == ("exit", "1")
    proximity.release("item:source")
    assert not proximity._watches and not proximity._sources and not proximity._members


async def test_failure_isolated_and_owner_release_is_idempotent(caplog):
    proximity = Proximity()
    received = []

    async def failed(event):
        raise RuntimeError("broken trigger")

    async def receive(event):
        received.append(event.kind)

    release = proximity.watch(
        "item:source", "a", source_id="source", point=point, radius=1, callback=failed
    )
    proximity.watch(
        "item:source", "b", source_id="source", point=point, radius=1, callback=receive
    )
    await proximity.move("actor", point())
    assert received == ["enter"] and "broken trigger" in caplog.text
    proximity.release("item:source")
    release()
    proximity.reset()
    await proximity.move("actor", point(1))
    assert received == ["enter"]


@pytest.mark.parametrize("provider", ["point", "carrier"])
async def test_failed_source_preserves_membership_and_other_committed_events(
    world, caplog, provider
):
    server = world.server
    actor = world.join("Builder", x=0, y=0)
    await server.runtime_events.connected(actor)
    item = server.item_service.default_item(actor, "widget")
    server.item_service.add_item(item)
    events = []
    broken = False
    available = True

    async def observe(event):
        events.append((event.kind, event.related_id))

    def source():
        if broken and provider == "point":
            raise ValueError("source point unavailable")
        return point() if available else None

    def carrier():
        if broken and provider == "carrier":
            raise ValueError("carrier unavailable")
        return actor.id

    server.proximity.watch(
        "owner:broken",
        "broken",
        source_id=item.id,
        point=source,
        source_actor=carrier,
        radius=1,
        callback=observe,
    )
    server.proximity.watch(
        "owner:healthy",
        "healthy",
        source_id=item.id,
        point=point,
        radius=1,
        callback=observe,
    )
    server.world_events.subscribe("audit", ("item_updated",), observe)
    broken = True
    actor.x = 5
    await server.delivery.broadcast(client_position_packet(actor))
    await server.item_runtime.broadcast_item(item)
    await server.item_runtime.broadcast_item(item)
    assert events == [
        ("exit", "healthy"),
        ("item_updated", None),
        ("item_updated", None),
    ]
    assert server.proximity._members[actor.id] == {"broken"}
    assert (
        sum(
            record.message
            == "proximity source failed owner=owner:broken identity=broken"
            for record in caplog.records
        )
        == 1
    )

    broken = False
    available = False
    await server.item_runtime.broadcast_item(item)
    assert events[-2:] == [("exit", "broken"), ("item_updated", None)]
    available = True
    await server.item_runtime.broadcast_item(item)
    actor.x = 0
    await server.delivery.broadcast(client_position_packet(actor))
    assert events[-2:] == [("enter", "broken"), ("enter", "healthy")]


def test_failing_source_during_registration_leaves_no_watch():
    proximity = Proximity()

    def broken():
        raise ValueError("source unavailable")

    async def observe(_event):
        pass

    with pytest.raises(ValueError, match="source unavailable"):
        proximity.watch(
            "owner", "watch", source_id="item", point=broken, radius=1, callback=observe
        )
    assert not proximity._sources and not proximity._watches


@pytest.mark.parametrize("radius", [-1, float("nan"), float("inf")])
def test_invalid_watch_is_rejected_before_registration(radius):
    proximity = Proximity()
    with pytest.raises(ValueError):
        proximity.watch(
            "item:source",
            "watch",
            source_id="source",
            point=point,
            radius=radius,
            callback=None,
        )
    assert not proximity._watches


async def test_attached_source_moves_atomically_with_actor_and_rebinds_on_transfer():
    proximity = Proximity()
    positions = {"carrier": point(), "observer": point(), "receiver": point(30)}
    owner = "carrier"
    events = []

    async def receive(event):
        events.append((event.kind, event.entity_id))

    for actor, position in positions.items():
        await proximity.move(actor, position)
    proximity.watch(
        "item:source",
        "watch",
        source_id="source",
        point=lambda: positions[owner],
        source_actor=lambda: owner,
        radius=2,
        callback=receive,
    )
    positions["carrier"] = point(20)
    await proximity.move("carrier", positions["carrier"])
    assert events == [("exit", "observer")]
    owner = "receiver"
    await proximity.refresh_source("source")
    assert events == [("exit", "observer"), ("exit", "carrier"), ("enter", "receiver")]
    assert proximity._anchors == {"receiver": {"watch"}}
    positions["carrier"] = point(40)
    await proximity.move("carrier", positions["carrier"])
    positions["receiver"] = point(35)
    await proximity.move("receiver", positions["receiver"])
    assert len(events) == 3
    proximity.release_source("source")
    assert not proximity._anchors and not proximity._attached and not proximity._members
