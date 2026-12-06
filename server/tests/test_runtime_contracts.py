"""Optional runtime contracts reject malformed hooks and packet ownership before startup."""

from types import SimpleNamespace
from typing import Literal
import pytest
from app.items.runtime_contract import bind_runtime_hooks
from app.items.runtime_packets import RuntimePacket, RuntimePacketRegistry
from app.models import BasePacket


async def shutdown():
    pass


@pytest.mark.parametrize(
    "hook",
    [
        dict(start=lambda required: None),
        dict(item_removed=lambda item: None),
        dict(project_item=3),
    ],
)
def test_invalid_optional_hooks_are_rejected(hook):
    with pytest.raises(TypeError, match="hook"):
        bind_runtime_hooks(SimpleNamespace(shutdown=shutdown, **hook))


class Request(BasePacket):
    type: Literal["sample_request"] = "sample_request"


class BuiltinShadow(BasePacket):
    type: Literal["move"] = "move"


async def handle(client, packet):
    pass


def test_packet_schemas_reject_collisions_and_are_visible_to_contract_tools():
    registry = RuntimePacketRegistry()
    with pytest.raises(ValueError, match="Duplicate"):
        registry.register(
            RuntimePacket(BuiltinShadow, handle, "item.use", "item_updates")
        )
    packet = RuntimePacket(Request, handle, "item.use", "item_updates")
    registry.register(packet)
    assert registry.models["sample_request"] is Request
    assert "move" in registry.models
    registry.models.clear()
    assert registry.find("sample_request") is packet
    with pytest.raises(ValueError, match="Duplicate"):
        registry.register(packet)


def test_packet_policy_cannot_bypass_rate_limits_or_use_unvalidated_envelopes():
    registry = RuntimePacketRegistry()
    with pytest.raises(ValueError, match="rate limit"):
        registry.register(RuntimePacket(Request, handle, "item.use", "unknown"))
    with pytest.raises(ValueError, match="envelope"):
        registry.register(RuntimePacket(object, handle, "item.use", "item_updates"))
