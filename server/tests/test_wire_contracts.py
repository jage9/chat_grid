"""The installed packet registry and actual serialization own cross-client artifacts."""

from pathlib import Path
from typing import Literal

import pytest
from pydantic import ValidationError

from app.items.runtime_packets import RuntimePacket, RuntimePacketRegistry
from app.models import BasePacket
from tools.protocol_contracts import artifacts, packet_models, serialized_cases
from tools.session_contracts import serialized_session


def test_generated_wire_artifacts_match_installed_runtime_registry(world):
    root = Path(__file__).resolve().parents[2]
    for name, generated in artifacts(
        world.server.item_runtime.packet_schemas.models
    ).items():
        assert (root / name).read_text(encoding="utf-8") == generated, (
            f"{name} is stale. Run cd server && python -m tools.protocol_contracts --write"
        )


def test_generated_playback_defaults_are_repeatable_and_real_instances_stay_unique():
    from app.protocol_models.audio import WorldSoundPacket

    values = dict(
        type="world_sound",
        sound="/sounds/wall.ogg",
        x=0,
        y=0,
        z=0,
        acousticZoneId="floor:0",
    )
    assert (
        WorldSoundPacket(**values).playbackId != WorldSoundPacket(**values).playbackId
    )
    assert serialized_cases() == serialized_cases()


async def test_actual_session_wire_artifact_covers_admission_builder_items_permissions_and_reconnect(
    world,
):
    path = (
        Path(__file__).resolve().parents[2]
        / "client/src/network/fixtures/sessionContracts.json"
    )
    assert path.read_text(encoding="utf-8") == await serialized_session(
        world.server, world.transport
    )


def test_every_declared_packet_has_minimal_and_populated_serialized_cases():
    cases = serialized_cases()
    for direction, models in packet_models().items():
        for name in models:
            rows = [
                row
                for row in cases
                if row["model"] == name and row["direction"] == direction
            ]
            assert {"minimal", "populated"} <= {row["variant"] for row in rows}


def test_each_request_model_rejects_wrong_discriminator_and_missing_required_fields():
    registered = packet_models()["request"]
    for row in serialized_cases():
        if row["direction"] != "request" or row["variant"] != "minimal":
            continue
        model = registered[row["model"]]
        with pytest.raises(ValidationError):
            model.model_validate(
                {**row["packet"], "type": "unregistered_contract_probe"}
            )
        for name, field in model.model_fields.items():
            if not field.is_required() or name == "type":
                continue
            raw = dict(row["packet"])
            raw.pop(name, None)
            with pytest.raises(ValidationError):
                model.model_validate(raw)


class PackageRequest(BasePacket):
    """A package's new wire contract needs no central request union edit."""

    type: Literal["contract_package_request"] = "contract_package_request"
    requestId: str
    amount: int


class AnotherPackageRequest(BasePacket):
    """Independent packages can choose the same local Python class name."""

    type: Literal["another_package_request"] = "another_package_request"
    requestId: str


async def handle_package(_client, _packet):
    pass


def test_package_class_name_collisions_do_not_hide_contracts():
    registry = RuntimePacketRegistry()
    original = AnotherPackageRequest.__name__
    try:
        AnotherPackageRequest.__name__ = PackageRequest.__name__
        for model in (PackageRequest, AnotherPackageRequest):
            registry.register(
                RuntimePacket(model, handle_package, "item.use", "item_updates")
            )
        generated = artifacts(registry.models)[
            "client/src/network/generated/requests.ts"
        ]
        assert '"contract_package_request"' in generated
        assert '"another_package_request"' in generated
        assert len(packet_models(registry.models)["request"]) == len(registry.models)
    finally:
        AnotherPackageRequest.__name__ = original


def test_package_registrations_participate_in_generated_types_and_samples():
    registry = RuntimePacketRegistry()
    registry.register(
        RuntimePacket(PackageRequest, handle_package, "item.use", "item_updates")
    )
    generated = artifacts(registry.models)["client/src/network/generated/requests.ts"]
    assert '"contract_package_request"' in generated
    assert '"requestId": string' in generated
    assert '"amount": number' in generated
    assert (
        len(
            [
                row
                for row in serialized_cases(registry.models)
                if row["model"] == "PackageRequest"
            ]
        )
        == 2
    )
