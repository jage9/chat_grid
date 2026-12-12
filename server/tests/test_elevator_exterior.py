"""Elevator exterior loops have independent authoring and durable sound references."""

import pytest

from app.elevator_runtime import elevator_acoustic_zone_id
from app.builder_authoring import revision
from app.elevator_authoring import candidate, project
from app.protocol_models.audio import WorldAcousticsPacket
from app.protocol_models.builder import (
    ElevatorRemovePacket,
    ElevatorUpsertPacket,
    StructureUpsertPacket,
)
from app.sound_library_actions import used_resources
from .conftest import make_elevator
from .test_elevator import author, current
from .test_effect_editor import edit as edit_effects
from .test_item_playback import playlist
from .test_sound_library import audio_bytes, open_sound_action, request, upload


async def set_field(world, actor, elevator, field, value=None, **operation):
    return await author(
        world,
        actor,
        action="set",
        elevatorId=elevator.id,
        field=field,
        value=value,
        expectedRevision=revision(current(world, elevator)),
        **operation,
    )


async def test_outside_sound_uses_the_library_and_independent_confirmed_controls(
    make_world, tmp_path
):
    world = make_world(state_file=tmp_path / "items.json")
    builder = world.join("Builder", x=10, y=10)
    elevator = make_elevator(
        world.server, emitSound="sound:builtin-roll", emitVolume=33, emitRange=8
    )
    fields = {row["id"]: row for row in project(elevator, existing=True)}
    assert fields["outsideEmitSound"]["valueType"] == "sound"
    assert fields["outsideEmitSound"]["value"] == ""
    assert "outsideEmitVolume" not in fields
    hum = (await upload(world, builder, audio_bytes())).soundId
    selected = await set_field(
        world, builder, elevator, "outsideEmitSound", playlist(world)
    )
    assert selected.ok
    projected = world.transport.last_packet_of_type(builder, ElevatorUpsertPacket)
    assert projected.elevator.outsideSoundPlayback.entryName == "Entry 1"
    assert projected.elevator.soundPlayback.kind == "recording"
    assert projected.elevator.soundPlayback.url == "/sounds/roll.ogg"
    assert projected.elevator.soundPlayback.sequence is not None
    refused = await set_field(
        world, builder, elevator, "outsideEmitSound", "https://example.com/motor.ogg"
    )
    assert not refused.ok and "sound library" in refused.message
    assert (
        await set_field(
            world, builder, elevator, "outsideEmitSound", f"  sound:{hum}  "
        )
    ).ok
    inspected = await author(world, builder, action="inspect", elevatorId=elevator.id)
    fields = {row["id"]: row for row in inspected.fields}
    assert (
        fields["outsideEmitSound"]["displayValue"]
        == world.server.sound_library.find(hum).name
    )
    assert fields["outsideEmitVolume"]["value"] == 100
    assert fields["outsideEmitRange"]["value"] == 15
    assert (await set_field(world, builder, elevator, "outsideEmitVolume", 50)).ok
    adjusted = await set_field(
        world, builder, elevator, "outsideEmitVolume", operation="next"
    )
    assert adjusted.ok
    assert (
        next(row for row in adjusted.fields if row["id"] == "outsideEmitVolume")[
            "value"
        ]
        == 51
    )
    assert (await set_field(world, builder, elevator, "outsideEmitRange", 19)).ok
    saved = current(world, elevator)
    assert (saved.emitSound, saved.emitVolume, saved.emitRange) == (
        "sound:builtin-roll",
        33,
        8,
    )
    assert (
        saved.outsideEmitSound,
        saved.outsideEmitVolume,
        saved.outsideEmitRange,
    ) == (f"sound:{hum}", 51, 19)
    assert not (await set_field(world, builder, elevator, "outsideEmitVolume", 101)).ok
    assert not (await set_field(world, builder, elevator, "outsideEmitRange", 0)).ok
    builder.permissions.clear()
    assert not (await set_field(world, builder, elevator, "outsideEmitSound", "")).ok
    assert current(world, elevator).outsideEmitSound == f"sound:{hum}"


async def test_sound_usage_replace_and_removal_cover_both_elevator_assignments(
    make_world, tmp_path
):
    world = make_world(state_file=tmp_path / "items.json")
    builder = world.join("Builder")
    sound_id = (await upload(world, builder, audio_bytes())).soundId
    removal = await open_sound_action(world, builder, sound_id, "remove")
    assert removal.view.kind == "confirm"
    elevator = make_elevator(
        world.server,
        emitSound=f"sound:{sound_id}",
        outsideEmitSound=f"sound:{sound_id}",
    )
    assert used_resources(world.server)[sound_id] == [
        f"{elevator.name}, Emitted sound",
        f"{elevator.name}, Outside emitted sound",
    ]
    removed = await request(
        world, builder, "context", interaction=removal.view.submit.model_dump()
    )
    assert not removed.ok and "used by 2" in removed.message
    replaced = await request(
        world, builder, "replace_all", soundId=sound_id, replacementId="builtin-roll"
    )
    assert replaced.ok and replaced.message == "Replaced 2 sound assignments."
    upsert = world.transport.last_packet_of_type(builder, ElevatorUpsertPacket)
    assert (
        upsert.elevator.emitSound
        == upsert.elevator.outsideEmitSound
        == "sound:builtin-roll"
    )
    assert (await request(world, builder, "remove", soundId=sound_id)).ok
    assert (await set_field(world, builder, elevator, "outsideEmitSound", "none")).ok
    assert used_resources(world.server)["builtin-roll"] == [
        f"{elevator.name}, Emitted sound"
    ]


def test_outside_settings_survive_restart_and_old_elevators_default_to_silence(
    make_world, tmp_path
):
    path = tmp_path / "items.json"
    world = make_world(state_file=path)
    elevator = make_elevator(
        world.server,
        emitSound="legacy-cabin",
        emitVolume=40,
        outsideEmitSound="sound:builtin-roll",
        outsideEmitVolume=27,
        outsideEmitRange=9,
        emitSoundSpeed=30,
        emitSoundTempo=40,
        emitInitialDelay=1,
        emitLoopDelay=2,
        emitEffects=[{"effect": "low_pass", "value": 25}],
        outsideEmitSoundSpeed=70,
        outsideEmitSoundTempo=80,
        outsideEmitInitialDelay=3,
        outsideEmitLoopDelay=4,
        outsideEmitEffects=[{"effect": "reverb", "value": 75}],
        outsideDirectional=True,
        outsideFacing=225,
    )
    world.server.elevator_service.save_state()
    restarted = make_world(state_file=path).server
    loaded = restarted.elevator_service.get(elevator.id)
    assert (loaded.emitSound, loaded.emitVolume) == ("legacy-cabin", 40)
    assert (
        loaded.outsideEmitSound,
        loaded.outsideEmitVolume,
        loaded.outsideEmitRange,
    ) == ("sound:builtin-roll", 27, 9)
    for field in (
        "emitSoundSpeed",
        "emitSoundTempo",
        "emitInitialDelay",
        "emitLoopDelay",
        "emitEffects",
        "outsideEmitSoundSpeed",
        "outsideEmitSoundTempo",
        "outsideEmitInitialDelay",
        "outsideEmitLoopDelay",
        "outsideEmitEffects",
        "outsideDirectional",
        "outsideFacing",
    ):
        assert getattr(loaded, field) == getattr(elevator, field)
    old = {
        key: value
        for key, value in loaded.model_dump().items()
        if not key.startswith("outside")
    }
    legacy = candidate(old)
    assert (
        legacy.outsideEmitSound,
        legacy.outsideEmitVolume,
        legacy.outsideEmitRange,
    ) == ("", 100, 15)
    assert legacy.outsideEmitEffects == [] and legacy.outsideDirectional is False


@pytest.mark.parametrize(
    "field,value",
    [
        ("outsideEmitVolume", -1),
        ("outsideEmitVolume", True),
        ("outsideEmitRange", 21),
        ("outsideEmitRange", 1.5),
        ("outsideEmitSoundSpeed", 101),
        ("outsideEmitSoundTempo", -1),
        ("outsideEmitInitialDelay", 301),
        ("outsideEmitLoopDelay", -1),
        ("outsideFacing", 361),
    ],
)
def test_invalid_saved_exterior_settings_do_not_replace_elevators(world, field, value):
    elevator = make_elevator(world.server)
    saved = world.server.elevator_service.dump_state()
    saved[0][field] = value
    with pytest.raises(ValueError):
        world.server.elevator_service.restore_state(saved)
    assert current(world, elevator) is elevator


async def test_outside_standard_controls_share_cabin_metadata_and_validation(world):
    builder = world.join("Builder")
    elevator = make_elevator(
        world.server,
        emitSound="sound:builtin-roll",
        outsideEmitSound="sound:builtin-roll",
        directional=True,
        outsideDirectional=True,
    )
    settings = {
        "emitSoundSpeed": ("outsideEmitSoundSpeed", 72.5),
        "emitSoundTempo": ("outsideEmitSoundTempo", 66.5),
        "emitInitialDelay": ("outsideEmitInitialDelay", 2.5),
        "emitLoopDelay": ("outsideEmitLoopDelay", 3.5),
        "directional": ("outsideDirectional", True),
        "facing": ("outsideFacing", 225),
    }
    fields = {row["id"]: row for row in project(elevator, existing=True)}
    for cabin, (outside, value) in settings.items():
        assert fields[outside]["valueType"] == fields[cabin]["valueType"]
        assert fields[outside].get("range") == fields[cabin].get("range")
        assert (await set_field(world, builder, elevator, outside, value)).ok
        assert getattr(current(world, elevator), cabin) == getattr(elevator, cabin)
        assert getattr(current(world, elevator), outside) == value
    assert fields["outsideEmitEffects"]["displayValue"] == "0 effects"
    assert not (
        await set_field(world, builder, elevator, "outsideEmitSoundSpeed", 101)
    ).ok


async def test_outside_effect_editor_targets_only_its_chain_and_rechecks_revision_and_permission(
    world,
):
    builder = world.join("Builder")
    elevator = make_elevator(
        world.server,
        emitSound="sound:builtin-roll",
        outsideEmitSound="sound:builtin-roll",
        emitEffects=[{"effect": "low_pass", "value": 25}],
    )
    opened = await edit_effects(world, builder, "elevator_outside", elevator.id)
    assert opened["ok"] and opened["chain"] == []
    added = await edit_effects(
        world,
        builder,
        "elevator_outside",
        elevator.id,
        "add",
        "add:reverb",
        opened["revision"],
    )
    assert added["ok"] and added["chain"][0]["effect"] == "reverb"
    saved = current(world, elevator)
    assert saved.emitEffects == elevator.emitEffects
    assert saved.outsideEmitEffects[0].effect == "reverb"
    shown = {row["id"]: row for row in project(saved, existing=True)}
    assert shown["outsideEmitEffects"]["displayValue"] == "1 effects"
    stale = await edit_effects(
        world,
        builder,
        "elevator_outside",
        elevator.id,
        "0",
        "remove",
        opened["revision"],
    )
    assert stale["message"] == "Effects changed. Review and retry."
    assert stale["chain"] == added["chain"]
    builder.permissions.clear()
    denied = await edit_effects(
        world,
        builder,
        "elevator_outside",
        elevator.id,
        "0",
        "remove",
        added["revision"],
    )
    assert not denied["ok"]
    assert current(world, elevator).outsideEmitEffects == saved.outsideEmitEffects


async def test_exterior_anchor_follows_car_and_uses_world_walls_and_cabin_barrier(
    make_world,
):
    world = make_world(
        structure_presets={"brick": {"title": "Brick", "soundTransmission": 0.4}}
    )
    server = world.server
    car = make_elevator(
        server,
        emitSound="sound:builtin-roll",
        emitRange=10,
        outsideEmitSound="sound:builtin-clock",
        outsideEmitRange=4,
    )
    runtime = server.elevator_runtime
    zone = elevator_acoustic_zone_id(car.id)
    rider = world.join(
        "Rider", x=10, y=10, elevator_id=car.id, acoustic_enclosure_zone_id=zone
    )
    outside = world.join("Outside", x=11, y=10)
    far = world.join("Far", x=15, y=10)
    cabin, exterior = f"{zone}:emit", f"{zone}:outsideEmit"

    def snapshot(listener):
        packet = server.world_acoustics.project(listener, object())
        return {source.id: source for source in packet.upserts}

    def changed(listener):
        packet = world.transport.last_packet_of_type(listener, WorldAcousticsPacket)
        return {source.id: source for source in packet.upserts}

    outdoor = snapshot(outside)
    assert outdoor[exterior].acousticZoneId == "floor:0"
    assert outdoor[exterior].barriers == []
    assert outdoor[cabin].barriers[0].soundTransmission == 0.25
    indoor = snapshot(rider)
    assert indoor[exterior].barriers[0].strength == 1
    assert indoor[cabin].barriers == []
    distant = snapshot(far)
    assert cabin in distant and exterior not in distant

    wall = server.structure_service.add_wall(
        outside, preset_id="brick", direction="west"
    )
    await server.delivery.broadcast(
        StructureUpsertPacket(type="structure_upsert", structure=wall)
    )
    assert changed(outside)[exterior].gain == 0.4
    live = runtime.live(car.id)
    live.state, live.doorOpen = "door_open", True
    await server.delivery.broadcast(runtime.upsert_packet(car))
    assert changed(rider)[exterior].barriers[0].strength == 0
    live.state, live.doorOpen = "moving", False
    await runtime._travel_position(car, 10, 10, 3)
    moved = changed(outside)[exterior]
    assert (moved.x, moved.y, moved.z, moved.acousticZoneId) == (10, 10, 3, "floor:3")

    server.elevator_service.remove(car.id)
    await server.delivery.broadcast(
        ElevatorRemovePacket(type="elevator_remove", elevatorId=car.id)
    )
    removed = world.transport.last_packet_of_type(outside, WorldAcousticsPacket)
    assert {cabin, exterior} <= set(removed.removedIds)
