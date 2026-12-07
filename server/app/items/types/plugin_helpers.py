"""Compose item definitions with explicit reusable capability ownership."""

from __future__ import annotations

from copy import deepcopy
from types import SimpleNamespace
from typing import Any
from collections.abc import Callable
from ...item_types import Hydrate, HydratePlacement
from ...protocol_models.items import WorldItem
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
    hydrate: Hydrate | None = None,
    hydrate_placement: HydratePlacement | None = None,
    occupied_elevations: Callable[[WorldItem], tuple[int, ...]] | None = None,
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
    if not isinstance(exports.get("VARIABLE_BOUNDS", False), bool):
        raise TypeError("VARIABLE_BOUNDS must be boolean.")
    inspect_keys = exports.get("INSPECT_PROPERTIES", ())
    if (
        not isinstance(inspect_keys, tuple)
        or any(not isinstance(key, str) or not key for key in inspect_keys)
        or len(set(inspect_keys)) != len(inspect_keys)
    ):
        raise ValueError("INSPECT_PROPERTIES must name unique fields in order.")
    exports.update(
        validate_update=validate_update,
        use_item=use_item,
        hydrate=hydrate,
        hydrate_placement=hydrate_placement,
        occupied_elevations=occupied_elevations,
    )
    if project_display is not None:
        exports["project_display"] = project_display
    if interact is not None:
        exports["interact"] = interact
    if secondary_use_item is not None:
        exports["secondary_use_item"] = secondary_use_item
    compose_capabilities(exports, capabilities, override_actions=override_actions)
    exports["OVERRIDE_RUNTIME_HOOKS"] = override_runtime_hooks
    return SimpleNamespace(**exports)
