"""Live regions and ambiance use inclusive three-dimensional geometry."""

from app.acoustic_zones import client_position_packet
from app.acoustics import AcousticPoint
from app.landmarks import nearest_point
from app.models import AmbianceRegion, Incline, NamedRegion, WorldAcousticsPacket
from app.world_audio_sources import ambiance_source
from app.world_readouts import landmark_list


def volume(**overrides):
    return {
        "id": "hall",
        "name": "Hall",
        "startX": 0,
        "startY": 0,
        "startZ": 1,
        "endX": 2,
        "endY": 2,
        "endZ": 3,
        **overrides,
    }


def test_one_ambiance_anchor_clamps_to_the_nearest_point_in_three_dimensions():
    source = ambiance_source(AmbianceRegion(**volume(), soundId="wind", fadeDistance=2))
    assert source.id == "ambiance:hall"
    inside = AcousticPoint(0.5, 1, 2.5, "elevator:car")
    assert source.admission_point(inside) == AcousticPoint(0.5, 1, 2.5, "floor:2.5")
    for z, expected in ((-0.5, 1), (4.5, 3)):
        assert (
            source.admission_point(AcousticPoint(1, 1, z, f"floor:{z}")).z == expected
        )
    assert source.admission_point(AcousticPoint(1, 1, 5.1, "floor:5.1")) is None


async def test_volume_membership_crosses_boundaries_while_riding_a_car(world):
    server = world.server
    rider = world.join(
        "Rider",
        x=1,
        y=1,
        z=0,
        elevator_id="car",
        acoustic_enclosure_zone_id="elevator:car",
    )
    server.region_service.restore_state([volume()])
    seen = []

    async def note(event):
        seen.append((event.kind, event.related_id))

    server.world_events.subscribe("test:hall", ["enter", "exit"], note)
    for z in (0, 1, 2, 3, 4):
        rider.z = z
        await server.delivery.broadcast(client_position_packet(rider))
    assert seen == [("enter", "hall"), ("exit", "hall")]


async def test_fractional_incline_position_drives_landmarks_and_environment(world):
    server = world.server
    ramp = Incline(
        id="ramp",
        name="Ramp",
        startX=0,
        startY=0,
        startZ=0,
        direction="north",
        length=4,
        stepLengthTenths=5,
        heightChangeTenths=5,
    )
    server.incline_service.inclines[ramp.id] = ramp
    # At step 3 the rounded grid cell is (0, 1, 1) and the geometry is (0, 1.5, 1.5).
    walker = world.join("Walker", x=0, y=1, z=1, incline_id=ramp.id, incline_progress=3)
    region = NamedRegion(
        **volume(effects=[{"effect": "reverb", "value": 50, "amount": 50}])
    )
    server.region_service.restore_state([region.model_dump()])
    await server.delivery.broadcast(client_position_packet(walker))
    assert nearest_point(region, 0, 1.5, 1.5) == (0, 1.5, 1.5)
    row = next(row for row in landmark_list(server, walker) if row.id == region.id)
    assert (row.x, row.y, row.z, row.direction) == (0, 1.5, 1.5, "here")
    packet = world.transport.last_packet_of_type(walker, WorldAcousticsPacket)
    assert packet.listenerContext.environmentId == "region:hall"
    assert packet.listenerContext.position.model_dump() == {"x": 0, "y": 1.5, "z": 1.5}
