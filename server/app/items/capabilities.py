"""Ordered composition of owned item state, validation, controls and actions."""

from __future__ import annotations

from collections.abc import Callable, Mapping
from copy import deepcopy
from dataclasses import dataclass, field, fields
from inspect import signature, iscoroutinefunction
from typing import Any, TYPE_CHECKING

from ..item_types import Hydrate, ItemUseResult, ItemInteractionResult
from ..field_metadata import merge_property_metadata
from ..protocol_models.items import WorldItem, ItemInteractionAction

if TYPE_CHECKING:
    from ..platform_service import PlatformService
    from .runtime_services import RuntimeServices
    from .runtime_contract import RuntimeHooks

Validator = Callable[[WorldItem, dict], dict]
UseAction = Callable[[WorldItem, str], ItemUseResult]
InteractionAction = Callable[
    [WorldItem, ItemInteractionAction, str | None], ItemInteractionResult
]
Metadata = dict[str, dict[str, object]]


@dataclass(frozen=True)
class CapabilityActions:
    """Exclusive synchronous action owners; authored overrides must be explicit."""

    use_item: UseAction | None = None
    secondary_use_item: UseAction | None = None
    interact: InteractionAction | None = None


@dataclass(frozen=True)
class ItemCapability:
    """Own reusable fields and behavior without changing effective permissions.

    Definition values override defaults and metadata. A metadata adapter applies
    a capability's conditional-control policy afterward, only to its own fields.
    Runtime hooks remain registered through the existing RuntimeHooks contract.
    """

    name: str
    params: tuple[str, ...] = ()
    defaults: dict[str, object] = field(default_factory=dict)
    metadata: Metadata = field(default_factory=dict)
    editable: tuple[str, ...] = ()
    validate: Validator | None = None
    hydrate: Hydrate | None = None
    actions: CapabilityActions = field(default_factory=CapabilityActions)
    configure_metadata: Callable[[Metadata], Metadata] | None = None
    runtime_factory: Callable[[RuntimeServices, str, object], RuntimeHooks] | None = (
        None
    )

    @property
    def owned_fields(self) -> tuple[str, ...]:
        """Return deterministic ownership for state and presentation fields."""
        return tuple(
            dict.fromkeys(
                (*self.params, *self.defaults, *self.metadata, *self.editable)
            )
        )


def validate_sync_callback(callback: Callable, arity: int, description: str) -> None:
    """Require a synchronous callable accepting the package contract's arguments."""
    if (
        not callable(callback)
        or iscoroutinefunction(callback)
        or iscoroutinefunction(getattr(callback, "__call__", None))
    ):
        raise TypeError(f"{description} must be synchronous and callable.")
    try:
        signature(callback).bind(*(object() for _ in range(arity)))
    except (TypeError, ValueError) as error:
        raise TypeError(f"Invalid {description} signature.") from error


def compose_capabilities(
    exports: dict[str, Any],
    capabilities: tuple[ItemCapability, ...],
    *,
    override_actions: tuple[str, ...] = (),
) -> None:
    """Compose in declared order, rejecting overlapping owners and implicit overrides."""
    names: set[str] = set()
    owners: dict[str, str] = {}
    actions: dict[str, Callable] = {}
    defaults: dict[str, object] = {}
    metadata: Metadata = {}
    params = list(exports.get("PARAM_KEYS", ()))
    editable = list(exports.get("EDITABLE_PROPERTIES", ()))
    hydrators: list[Hydrate] = []
    for capability in capabilities:
        if not isinstance(capability, ItemCapability):
            raise TypeError(
                "Compose ItemCapability records, not unregistered descriptors."
            )
        if not capability.name.strip() or capability.name in names:
            raise ValueError(f"Duplicate or empty item capability: {capability.name!r}")
        names.add(capability.name)
        if len(set(capability.params)) != len(capability.params) or len(
            set(capability.editable)
        ) != len(capability.editable):
            raise ValueError(f"Duplicate fields in capability {capability.name}.")
        if not isinstance(capability.actions, CapabilityActions):
            raise TypeError("Capability actions must declare typed action ownership.")
        for key in capability.owned_fields:
            if not isinstance(key, str) or not key.strip():
                raise ValueError("Capability field names must be nonempty strings.")
            if key in owners:
                raise ValueError(
                    f"Capability field {key!r} owned by both {owners[key]} and {capability.name}."
                )
            owners[key] = capability.name
        if capability.validate is not None:
            validate_sync_callback(capability.validate, 2, "capability validator")
        if capability.hydrate is not None:
            validate_sync_callback(capability.hydrate, 3, "capability hydrator")
            hydrators.append(capability.hydrate)
        if capability.configure_metadata is not None:
            validate_sync_callback(
                capability.configure_metadata, 1, "capability metadata adapter"
            )
        if capability.runtime_factory is not None:
            validate_sync_callback(
                capability.runtime_factory, 3, "capability runtime factory"
            )
        for action in fields(CapabilityActions):
            callback = getattr(capability.actions, action.name)
            if callback is None:
                continue
            if action.name in actions:
                raise ValueError(f"Conflicting capability action: {action.name}")
            validate_sync_callback(
                callback, 3 if action.name == "interact" else 2, "capability action"
            )
            actions[action.name] = callback
        defaults.update(deepcopy(capability.defaults))
        metadata.update(deepcopy(capability.metadata))
        params.extend((*capability.params, *capability.defaults))
        editable.extend(capability.editable)
    overrides = set(override_actions)
    if len(overrides) != len(override_actions) or overrides - actions.keys():
        raise ValueError(
            "Action overrides must name unique, provided capability actions."
        )
    for name, callback in actions.items():
        if exports.get(name) is not None:
            if name not in overrides:
                raise ValueError(f"Declare an explicit authored override for {name}.")
        else:
            if name in overrides:
                raise ValueError(f"Authored override {name} has no implementation.")
            exports[name] = callback
    defaults.update(deepcopy(exports.get("DEFAULT_PARAMS", {})))
    metadata = merge_property_metadata(
        metadata, deepcopy(exports.get("PROPERTY_METADATA", {}))
    )
    for capability in capabilities:
        if capability.configure_metadata is not None:
            supplied = {
                key: deepcopy(metadata[key])
                for key in capability.owned_fields
                if key in metadata
            }
            configured = capability.configure_metadata(supplied)
            if (
                not isinstance(configured, dict)
                or configured.keys() - capability.owned_fields
            ):
                raise ValueError(
                    f"Capability {capability.name} configured unowned metadata."
                )
            metadata.update(configured)
    exports["DEFAULT_PARAMS"] = defaults
    exports["PROPERTY_METADATA"] = metadata
    exports["PARAM_KEYS"] = tuple(dict.fromkeys(params))
    exports["EDITABLE_PROPERTIES"] = tuple(dict.fromkeys(editable))
    exports["COMPOSED_CAPABILITIES"] = tuple(
        capability.name for capability in capabilities
    )
    exports["RUNTIME_CAPABILITIES"] = tuple(
        (capability.name, capability.runtime_factory)
        for capability in capabilities
        if capability.runtime_factory is not None
    )
    authored_validate: Validator | None = exports["validate_update"]
    if exports.get("hydrate") is not None:
        validate_sync_callback(exports["hydrate"], 3, "authored hydrator")
        hydrators.append(exports["hydrate"])
    if hydrators:

        def hydrate(
            item: WorldItem,
            raw_params: Mapping[str, Any],
            geometry: PlatformService | None,
        ) -> None:
            """Hydrate the staged item in declaration order before its placement is resolved."""
            for restore in hydrators:
                restore(item, raw_params, geometry)

        exports["hydrate"] = hydrate
    if exports.get("occupied_elevations") is not None:
        validate_sync_callback(exports["occupied_elevations"], 1, "occupied elevations")
    if exports.get("hydrate_placement") is not None:
        validate_sync_callback(exports["hydrate_placement"], 2, "placement hydrator")
    if authored_validate is not None:
        validate_sync_callback(authored_validate, 2, "authored validator")
    elif not any(capability.validate is not None for capability in capabilities):
        raise ValueError("An item must provide authored or capability validation.")
    for name, arity in (("use_item", 2), ("secondary_use_item", 2), ("interact", 3)):
        if exports.get(name) is not None:
            validate_sync_callback(exports[name], arity, "authored action")

    def validate(item: WorldItem, next_params: dict) -> dict:
        accepted: dict = {}
        for capability in capabilities:
            if capability.validate is not None:
                values = capability.validate(item, {**next_params, **accepted})
                if not isinstance(values, dict) or values.keys() - set(
                    (*capability.params, *capability.defaults)
                ):
                    raise ValueError(
                        f"Capability {capability.name} returned unowned state."
                    )
                accepted.update(values)
        authored = (
            authored_validate(item, {**next_params, **accepted})
            if authored_validate is not None
            else {}
        )
        return {**authored, **accepted}

    exports["validate_update"] = validate
    if not callable(exports.get("use_item")):
        raise ValueError("An item must provide a primary use action.")
