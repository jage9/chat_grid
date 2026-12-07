"""Compose capability hooks into the existing typed package callback record."""

from dataclasses import fields
from collections.abc import Awaitable
from functools import partial
from inspect import isawaitable
from typing import Any

from .runtime_contract import RuntimeHooks, bind_runtime_hooks
from ..protocol_models.items import WorldItem
from ..runtime_cleanup import drain_cleanup


def compose_runtime_hooks(
    capabilities: tuple[tuple[str, RuntimeHooks], ...],
    authored: RuntimeHooks,
    *,
    overrides: tuple[str, ...] = (),
) -> RuntimeHooks:
    """Start capabilities before the authored runtime and tear them down in reverse.

    Only lifecycle and item-removal hooks are sequential observers. Result hooks,
    including before_secondary_use/after_use booleans, retain one owner and their
    existing short-circuit meaning. An override selects the authored callback;
    it never merges results or discards another capability implicitly.
    """
    owners = (*capabilities, ("authored", authored))
    for _, hooks in capabilities:
        if not isinstance(hooks, RuntimeHooks):
            raise TypeError("Capability factories must return RuntimeHooks records.")
        bind_runtime_hooks(hooks)
    supported = tuple(
        field.name
        for field in fields(RuntimeHooks)
        if field.name not in {"start", "shutdown", "item_removed"}
    )
    if len(set(overrides)) != len(overrides) or set(overrides) - set(supported):
        raise ValueError("Runtime overrides must name unique exclusive hooks.")
    supplied: dict[str, Any] = {}
    used: set[str] = set()
    for name in supported:
        providers = [
            (owner, getattr(hooks, name))
            for owner, hooks in owners
            if getattr(hooks, name) is not None
        ]
        if len(providers) > 1:
            if (
                name not in overrides
                or getattr(authored, name) is None
                or len(providers) != 2
            ):
                raise ValueError(f"Conflicting runtime hook owners: {name}.")
            used.add(name)
        if providers:
            supplied[name] = providers[-1][1]
    if used != set(overrides):
        raise ValueError(
            "Runtime overrides must replace a capability with an authored hook."
        )

    async def start() -> None:
        for _, hooks in owners:
            if hooks.start is not None:
                result = hooks.start()
                if result is not None:
                    if not isawaitable(result):
                        raise TypeError(
                            "Runtime start must return None or an awaitable."
                        )
                    await result

    def shutdown() -> Awaitable[None]:
        return drain_cleanup(
            tuple((owner, hooks.shutdown) for owner, hooks in reversed(owners)),
            ordered=True,
        )

    removed = tuple(
        (owner, hooks.item_removed)
        for owner, hooks in owners
        if hooks.item_removed is not None
    )

    async def item_removed(item: WorldItem) -> None:
        await drain_cleanup(
            tuple((owner, partial(callback, item)) for owner, callback in removed),
            ordered=True,
        )

    supplied.update(
        start=start, shutdown=shutdown, item_removed=item_removed if removed else None
    )
    return RuntimeHooks(**supplied)
