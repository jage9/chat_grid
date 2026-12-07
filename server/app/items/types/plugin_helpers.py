"""Compose item definitions with explicit reusable capability ownership."""

from __future__ import annotations

from copy import deepcopy
from types import SimpleNamespace
from typing import Any
from ..capabilities import (
    ItemCapability,
    Validator,
    UseAction,
    InteractionAction,
    compose_capabilities,
)


def build_item_module(
    definition: Any,
    *,
    validate_update: Validator | None = None,
    use_item: UseAction | None = None,
    secondary_use_item: UseAction | None = None,
    interact: InteractionAction | None = None,
    project_display: Any = None,
    capabilities: tuple[ItemCapability, ...] = (),
    override_actions: tuple[str, ...] = (),
    override_runtime_hooks: tuple[str, ...] = (),
) -> Any:
    """Compose a module with explicit ownership, authored overrides and stable order."""
    exports: dict[str, Any] = {
        name: deepcopy(getattr(definition, name))
        for name in dir(definition)
        if name.isupper()
    }
    exports.update(validate_update=validate_update, use_item=use_item)
    if project_display is not None:
        exports["project_display"] = project_display
    if interact is not None:
        exports["interact"] = interact
    if secondary_use_item is not None:
        exports["secondary_use_item"] = secondary_use_item
    compose_capabilities(exports, capabilities, override_actions=override_actions)
    exports["OVERRIDE_RUNTIME_HOOKS"] = override_runtime_hooks
    return SimpleNamespace(**exports)
