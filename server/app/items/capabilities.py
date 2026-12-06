"""Ordered, explicit composition of reusable item definition capabilities."""

from __future__ import annotations

from copy import deepcopy
from dataclasses import dataclass, field
from typing import Any, Callable


@dataclass(frozen=True)
class ItemCapability:
    """Reusable fields and validation; item-authored values override defaults."""

    name: str
    defaults: dict[str, Any] = field(default_factory=dict)
    metadata: dict[str, dict[str, Any]] = field(default_factory=dict)
    editable: tuple[str, ...] = ()
    validate: Callable[[Any, dict], dict] | None = None
    actions: dict[str, Callable] = field(default_factory=dict)


def compose_capabilities(
    exports: dict[str, Any], capabilities: tuple[ItemCapability, ...]
) -> None:
    """Compose in registration order, rejecting ambiguous shared field owners.

    Type-specific metadata and defaults override shared values. Validators run
    before the type validator; their accepted fields survive type filtering.
    Every module receives fresh nested defaults and metadata.
    """

    names: set[str] = set()
    owners: dict[str, str] = {}
    defaults: dict[str, Any] = {}
    metadata: dict[str, dict[str, Any]] = {}
    editable: list[str] = []
    actions: dict[str, Callable] = {}
    for capability in capabilities:
        if not capability.name.strip() or capability.name in names:
            raise ValueError(f"duplicate or empty item capability: {capability.name!r}")
        names.add(capability.name)
        for action, callback in capability.actions.items():
            if action not in {"use_item", "secondary_use_item", "interact"}:
                raise ValueError(f"unknown capability action: {action}")
            if action in actions:
                raise ValueError(f"conflicting capability action: {action}")
            if not callable(callback):
                raise ValueError(f"non-callable capability action: {action}")
            actions[action] = callback
        for key in dict.fromkeys(
            (*capability.defaults, *capability.metadata, *capability.editable)
        ):
            if key in owners:
                raise ValueError(
                    f"capability field {key!r} owned by both {owners[key]} and {capability.name}"
                )
            owners[key] = capability.name
        defaults.update(deepcopy(capability.defaults))
        metadata.update(deepcopy(capability.metadata))
        editable.extend(capability.editable)
    defaults.update(deepcopy(exports.get("DEFAULT_PARAMS", {})))
    for key, value in exports.get("PROPERTY_METADATA", {}).items():
        metadata[key] = {**metadata.get(key, {}), **deepcopy(value)}
    exports["DEFAULT_PARAMS"] = defaults
    exports["PROPERTY_METADATA"] = metadata
    exports["PARAM_KEYS"] = tuple(
        dict.fromkeys((*exports.get("PARAM_KEYS", ()), *owners))
    )
    exports["EDITABLE_PROPERTIES"] = tuple(
        dict.fromkeys((*exports.get("EDITABLE_PROPERTIES", ()), *editable))
    )
    exports["COMPOSED_CAPABILITIES"] = tuple(
        capability.name for capability in capabilities
    )
    authored_validate = exports["validate_update"]
    for action, callback in actions.items():
        if exports.get(action) is None:
            exports[action] = callback

    def validate(item: Any, next_params: dict) -> dict:
        """Normalize shared fields before applying type-specific constraints."""

        accepted: dict = {}
        for capability in capabilities:
            if capability.validate is not None:
                values = capability.validate(item, {**next_params, **accepted})
                allowed = (
                    set(capability.defaults)
                    | set(capability.metadata)
                    | set(capability.editable)
                )
                if values.keys() - allowed:
                    raise ValueError(
                        f"capability {capability.name} returned unowned fields"
                    )
                accepted.update(values)
        return {**accepted, **authored_validate(item, {**next_params, **accepted})}

    exports["validate_update"] = validate
