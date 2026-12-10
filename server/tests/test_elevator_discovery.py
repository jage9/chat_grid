"""Walking onto a served elevator stop announces the elevator with the centered navigation cue."""

from app.elevator_runtime import set_elevator_membership

from .conftest import make_elevator, stop_at
from .test_arrival_connections import discover, move


def elevator_entries(arrival):
    return [e for e in (arrival.entries if arrival else []) if "Lift" in e.label]


async def test_walking_onto_a_served_stop_discovers_the_elevator(world):
    # The car is parked on another floor; its stop here is still a landing.
    car = make_elevator(world.server, heights=(0, 20, 40), landing=40, name="Lift")
    stops = [s.model_dump() for s in car.stops]
    stops[0]["name"] = "Market"
    world.server.elevator_service.update(car.id, {"stops": stops})
    player = world.join("Player", x=9, y=10, z=0)
    discover(world, player)

    arrival = await move(world, player, 1)
    (entry,) = elevator_entries(arrival)
    assert entry.label == "Lift, Market"
    assert entry.navigation is not None
    assert (entry.navigation.dx, entry.navigation.dy, entry.navigation.dz) == (0, 0, 0)

    # Staying put is quiet; leaving and coming back discovers it again.
    assert elevator_entries(discover(world, player)) == []
    assert elevator_entries(await move(world, player, -1)) == []
    assert [e.label for e in elevator_entries(await move(world, player, 1))] == [
        "Lift, Market"
    ]

    # Riding past stops and stepping out again stays quiet.
    set_elevator_membership(player, car.id)
    player.z = 20
    assert elevator_entries(discover(world, player)) == []
    set_elevator_membership(player, None)
    player.z = 40
    assert elevator_entries(discover(world, player)) == []


async def test_a_bypassed_waypoint_is_not_a_landing(world):
    car = make_elevator(world.server, heights=(0, 40), name="Lift")
    stops = [s.model_dump() for s in car.stops]
    stops[0]["bypass"] = True
    world.server.elevator_service.update(car.id, {"stops": stops})
    assert stop_at(car, 0)
    player = world.join("Player", x=9, y=10, z=0)
    discover(world, player)
    assert elevator_entries(await move(world, player, 1)) == []
