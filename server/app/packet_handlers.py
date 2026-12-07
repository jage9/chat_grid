"""Typed dispatch for validated packets after the session and mutation gates."""

from __future__ import annotations

from collections.abc import Awaitable, Callable
from inspect import iscoroutinefunction, signature
from typing import TypeVar, get_args

from .client import ClientConnection
from .protocol_models.common import BasePacket

Packet = TypeVar("Packet", bound=BasePacket)


class PacketHandlers:
    """Give each exact request model and wire discriminator one handler owner."""

    def __init__(self) -> None:
        self._handlers: dict[
            type[BasePacket], Callable[[ClientConnection, BasePacket], Awaitable[None]]
        ] = {}
        self._owners: dict[str, str] = {}

    def register(
        self,
        model: type[Packet],
        handler: Callable[[ClientConnection, Packet], Awaitable[None]],
        *,
        owner: str,
    ) -> None:
        """Register a concrete model callback without weakening its packet type."""
        if not isinstance(model, type) or not issubclass(model, BasePacket):
            raise ValueError("Packet handlers require a validated BasePacket model.")
        kinds = get_args(model.model_fields["type"].annotation)
        if len(kinds) != 1 or not isinstance(kinds[0], str):
            raise ValueError("A packet handler requires one literal discriminator.")
        kind = kinds[0]
        if model in self._handlers or kind in self._owners:
            raise ValueError(f"Packet {kind} already belongs to {self._owners[kind]}.")
        if not iscoroutinefunction(handler):
            raise ValueError("Packet handlers must be asynchronous.")
        try:
            signature(handler).bind(object(), object())
        except (TypeError, ValueError) as error:
            raise ValueError("Packet handlers require client and model.") from error

        async def dispatch(client: ClientConnection, packet: BasePacket) -> None:
            # Exact-model lookup below establishes this narrowing. Keep it here
            # so no untyped cast leaks into domain handlers or their callers.
            if not isinstance(packet, model):
                raise TypeError("Packet dispatch requires the registered model.")
            await handler(client, packet)

        self._handlers[model] = dispatch
        self._owners[kind] = owner

    async def handle(self, client: ClientConnection, packet: BasePacket) -> bool:
        """Consume a registered request, leaving other domains' models untouched."""
        handler = self._handlers.get(type(packet))
        if handler is None:
            return False
        await handler(client, packet)
        return True
