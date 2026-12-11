"""Discover declared wire contracts by domain, independently of the public facade."""

from . import (
    administration,
    audio,
    builder,
    chat,
    commands,
    context_actions,
    effects,
    items,
    library,
    player,
    session,
    spaces,
)
from .common import BasePacket

DOMAINS = (
    administration,
    audio,
    builder,
    chat,
    commands,
    context_actions,
    effects,
    items,
    library,
    player,
    session,
    spaces,
)


def wire_models() -> dict[str, type[BasePacket]]:
    """Return each domain's own packet classes, rejecting ambiguous class ownership."""
    result: dict[str, type[BasePacket]] = {}
    for domain in DOMAINS:
        for name, model in vars(domain).items():
            if (
                not isinstance(model, type)
                or not issubclass(model, BasePacket)
                or model.__module__ != domain.__name__
            ):
                continue
            if name in result:
                raise ValueError(f"Duplicate domain packet class: {name}")
            result[name] = model
    return result
