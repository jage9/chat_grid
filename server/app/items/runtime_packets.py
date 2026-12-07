"""Package packet models admitted through explicit authorization and validation policies."""

from __future__ import annotations
from collections.abc import Awaitable, Callable
from dataclasses import dataclass
from typing import get_args
from inspect import signature, iscoroutinefunction
from pydantic import BaseModel
from ..client import ClientConnection, RateLimitName
from ..protocol_models.common import BasePacket
from ..protocol_models.envelope import ClientPacket


@dataclass(frozen=True)
class RuntimePacket:
    """One custom request schema, its required grant/budget and exact model handler."""

    model: type[BasePacket]
    handler: Callable[[ClientConnection, BasePacket], Awaitable[None]]
    permission: str
    rate_limit: RateLimitName


class RuntimePacketRegistry:
    """Expose all authoritative schemas; custom registrations cannot replace builtins."""

    def __init__(self) -> None:
        self._models: dict[str, type[BaseModel]] = {}
        self._packets: dict[str, RuntimePacket] = {}
        for model in get_args(ClientPacket):
            discriminator = get_args(model.model_fields["type"].annotation)
            for value in discriminator:
                self._models[value] = model

    @property
    def models(self) -> dict[str, type[BaseModel]]:
        """Return a copy for parity tooling and schema publication."""
        return dict(self._models)

    def register(self, packet: RuntimePacket) -> None:
        """Reject duplicate discriminators, missing grants and invalid envelopes."""
        if not isinstance(packet.model, type) or not issubclass(
            packet.model, BasePacket
        ):
            raise ValueError("Custom packet requires the validated BasePacket envelope")
        values = get_args(packet.model.model_fields["type"].annotation)
        if len(values) != 1 or not isinstance(values[0], str) or not values[0]:
            raise ValueError("Custom packet requires one literal type")
        value = values[0]
        if value in self._models:
            raise ValueError(f"Duplicate packet schema: {value}")
        if not packet.permission.strip() or not callable(packet.handler):
            raise ValueError("Custom packet requires permission and handler")
        if packet.rate_limit not in get_args(RateLimitName):
            raise ValueError("Custom packet requires a known rate limit")
        if not iscoroutinefunction(packet.handler):
            raise ValueError("Custom packet handler must be asynchronous")
        try:
            signature(packet.handler).bind(object(), object())
        except TypeError as error:
            raise ValueError(
                "Custom packet handler requires client and model"
            ) from error
        self._models[value] = packet.model
        self._packets[value] = packet

    def find(self, kind: object) -> RuntimePacket | None:
        """Resolve only a registered literal before validating its payload."""
        return self._packets.get(kind) if isinstance(kind, str) else None
