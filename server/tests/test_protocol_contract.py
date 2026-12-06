"""Keep serialized server contracts and browser test inputs synchronized."""

import json
from pathlib import Path
from tests.protocol_cases import serialized_packets


def test_browser_contract_fixture_matches_server_serialization():
    fixture = (
        Path(__file__).parents[2] / "client/src/network/fixtures/serverPackets.json"
    )
    assert json.loads(fixture.read_text()) == serialized_packets()


def test_server_accepts_browser_typed_requests():
    from pydantic import TypeAdapter
    from app.models import ClientPacket

    fixture = (
        Path(__file__).parents[2] / "client/src/network/fixtures/browserRequests.json"
    )
    adapter = TypeAdapter(ClientPacket)
    for request in json.loads(fixture.read_text()):
        parsed = adapter.validate_python(request)
        assert parsed.type == request["type"]
        if "requestId" in request:
            assert parsed.requestId == request["requestId"]
