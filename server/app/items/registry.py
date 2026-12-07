"""Single source of truth for item-type module registration."""

from __future__ import annotations

from dataclasses import dataclass, field
from importlib import import_module
from functools import partial
from pathlib import Path
from inspect import iscoroutine, iscoroutinefunction, isawaitable, signature
from collections.abc import Awaitable
from typing import TYPE_CHECKING, Callable, Protocol, cast

from ..item_types import ItemUseResult
from ..protocol_models.items import WorldItem
from ..world_dataset import ItemDataset
from .runtime_registration import RuntimeRegistration

if TYPE_CHECKING:
    from .runtime_services import RuntimeServices
    from .runtime_contract import RuntimeHooks


class ItemRuntimePlugin(Protocol):
    """A required shutdown operation plus validated RuntimeHooks optional callbacks.

    Factories construct idle objects. RuntimeHooks binds callable signatures at
    registration; RuntimeServices supplies explicit operations without a reference
    to the server or dispatcher. Package startup occurs only after registration.
    """

    def shutdown(self) -> Awaitable[None]:
        """Cancel and join all resources owned by this runtime."""
        ...


if TYPE_CHECKING:
    from ..world_audio_sources import WorldAudioSource

AudioSourceProvider = Callable[[WorldItem, float], tuple["WorldAudioSource", ...]]


class ItemModule(Protocol):
    """Shape required by item modules consumed by catalog/handlers."""

    LABEL: str
    TOOLTIP: str
    EDITABLE_PROPERTIES: tuple[str, ...]
    CAPABILITIES: tuple[str, ...]
    USE_SOUND: str | None
    EMIT_SOUND: str | None
    USE_COOLDOWN_MS: int
    EMIT_RANGE: int
    DIRECTIONAL: bool
    DEFAULT_TITLE: str
    DEFAULT_PARAMS: dict
    PROPERTY_METADATA: dict[str, dict[str, object]]
    validate_update: Callable[[WorldItem, dict], dict]
    use_item: Callable[[WorldItem, str], ItemUseResult]
    secondary_use_item: Callable[[WorldItem, str], ItemUseResult] | None


@dataclass(frozen=True)
class ItemTypePlugin:
    """Runtime-loaded item type plugin metadata."""

    type: str
    order: int
    module: ItemModule
    runtime_factory: str | None = None
    audio_sources: AudioSourceProvider | None = None
    datasets: tuple[ItemDataset, ...] = ()


def _load_item_type_plugins(
    base_dir: Path | None = None, package: str | None = None
) -> list[ItemTypePlugin]:
    """Discover and load item-type plugins from `items/types/*/plugin.py`."""

    base_dir = base_dir or Path(__file__).resolve().parent / "types"
    package = package or f"{__package__}.types"
    plugins: list[ItemTypePlugin] = []
    if not base_dir.exists():
        raise RuntimeError(f"item type plugin directory missing: {base_dir}")

    for entry in sorted(base_dir.iterdir(), key=lambda path: path.name):
        if not entry.is_dir():
            continue
        if entry.name.startswith("__"):
            continue
        plugin_file = entry / "plugin.py"
        if not plugin_file.exists():
            # Ignore stale/partial directories (for example, leftover cache folders).
            continue
        plugin_module = import_module(f"{package}.{entry.name}.plugin")
        raw_plugin = getattr(plugin_module, "ITEM_TYPE_PLUGIN", None)
        if not isinstance(raw_plugin, dict):
            raise RuntimeError(f"invalid ITEM_TYPE_PLUGIN in {plugin_module.__name__}")
        type_id = raw_plugin.get("type")
        order = raw_plugin.get("order")
        module = raw_plugin.get("module")
        if not isinstance(type_id, str) or not type_id.strip():
            raise RuntimeError(f"plugin {plugin_module.__name__} missing string 'type'")
        if not isinstance(order, int):
            raise RuntimeError(f"plugin {plugin_module.__name__} missing int 'order'")
        if module is None:
            raise RuntimeError(f"plugin {plugin_module.__name__} missing 'module'")
        runtime_factory = raw_plugin.get("runtime_factory")
        if runtime_factory is not None and (
            not isinstance(runtime_factory, str) or not runtime_factory.isidentifier()
        ):
            raise RuntimeError(f"invalid runtime factory in {plugin_module.__name__}")
        audio_sources = raw_plugin.get("audio_sources")
        if audio_sources is not None and not callable(audio_sources):
            raise RuntimeError(
                f"plugin {plugin_module.__name__} has invalid audio_sources"
            )
        plugins.append(
            ItemTypePlugin(
                type=type_id.strip(),
                order=order,
                module=module,
                runtime_factory=runtime_factory,
                audio_sources=audio_sources,
                datasets=raw_plugin.get("datasets", ()),
            )
        )

    if not plugins:
        raise RuntimeError("no item type plugins discovered")

    seen: set[str] = set()
    for plugin in plugins:
        if plugin.type in seen:
            raise RuntimeError(f"duplicate item type plugin registered: {plugin.type}")
        seen.add(plugin.type)

    plugins.sort(key=lambda plugin: (plugin.order, plugin.type))
    return plugins


ITEM_PLUGINS: tuple[ItemTypePlugin, ...] = tuple(_load_item_type_plugins())


def item_datasets() -> tuple[ItemDataset, ...]:
    """Validate installed package declarations before constructing any storage."""
    result: list[ItemDataset] = []
    names: set[str] = set()
    for plugin in ITEM_PLUGINS:
        for spec in getattr(plugin, "datasets", ()):
            if (
                not isinstance(spec, ItemDataset)
                or not isinstance(spec.name, str)
                or not spec.name.isidentifier()
                or not callable(spec.create)
                or iscoroutinefunction(spec.create)
            ):
                raise ValueError("Invalid item dataset declaration.")
            if spec.name.casefold() in {"manifest", "grid_settings"}:
                raise ValueError(
                    f"Item dataset conflicts with world metadata: {spec.name}."
                )
            if spec.name.casefold() in names:
                raise ValueError(f"Duplicate item dataset: {spec.name}.")
            signature(spec.create).bind(None)
            if spec.warnings is not None:
                if not callable(spec.warnings) or iscoroutinefunction(spec.warnings):
                    raise TypeError("Dataset warnings must be synchronous.")
                signature(spec.warnings).bind({})
            names.add(spec.name.casefold())
            result.append(spec)
    return tuple(result)


ITEM_TYPE_ORDER: tuple[str, ...] = tuple(plugin.type for plugin in ITEM_PLUGINS)
ITEM_MODULES: dict[str, ItemModule] = {
    plugin.type: plugin.module for plugin in ITEM_PLUGINS
}


@dataclass
class RuntimePackages:
    """Constructed idle packages and the synchronous ownership behind their services."""

    runtimes: dict[str, ItemRuntimePlugin]
    services: dict[str, RuntimeServices]
    compose_hooks: dict[str, Callable[[RuntimeHooks], RuntimeHooks]] = field(
        default_factory=dict
    )

    def bind(self, kind: str, runtime: object) -> RuntimeHooks:
        """Compose into the existing typed hook record, retaining dynamic replacements."""
        from .runtime_contract import bind_runtime_hooks

        authored = bind_runtime_hooks(runtime)
        compose = self.compose_hooks.get(kind)
        return compose(authored) if compose is not None else authored

    def seal(self) -> None:
        """Complete registration without disposing resources needed after restoration."""
        for services in self.services.values():
            services.registration.seal()

    def dispose(self) -> None:
        """Release idle resources deterministically on constructor failure or final disposal."""
        for services in reversed(tuple(self.services.values())):
            services.registration.close()


def create_item_runtimes(host: RuntimeServices) -> RuntimePackages:
    """Construct idle packages, rolling back every acquired registration on failure."""
    from .runtime_composition import compose_runtime_hooks
    from .runtime_contract import RuntimeHooks

    async def idle_shutdown() -> None:
        """Provide the authored hook record for a capability-only package."""

    packages = RuntimePackages({}, {})
    try:
        for plugin in ITEM_PLUGINS:
            capability_factories = getattr(plugin.module, "RUNTIME_CAPABILITIES", ())
            overrides = getattr(plugin.module, "OVERRIDE_RUNTIME_HOOKS", ())
            if overrides and not capability_factories:
                raise ValueError("Runtime overrides require a capability runtime.")
            if plugin.runtime_factory is None and not capability_factories:
                continue
            services = host.for_registration(
                RuntimeRegistration("runtime:" + plugin.type)
            )
            packages.services[plugin.type] = services
            runtime: object
            if plugin.runtime_factory is not None:
                module = import_module(f"{__package__}.types.{plugin.type}.runtime")
                factory = getattr(module, plugin.runtime_factory, None)
                if not callable(factory):
                    raise RuntimeError(f"missing runtime factory for {plugin.type}")
                if iscoroutinefunction(factory):
                    raise TypeError(
                        "Runtime factories must construct idle objects synchronously."
                    )
                runtime = factory(services)
                if isawaitable(runtime):
                    if iscoroutine(runtime):
                        runtime.close()
                    raise TypeError(
                        "Runtime factories must return idle objects, not awaitables."
                    )
                if not callable(getattr(runtime, "shutdown", None)):
                    raise RuntimeError(f"runtime {plugin.type} requires shutdown()")
            else:
                runtime = RuntimeHooks(shutdown=idle_shutdown)
            if capability_factories:
                hooks = []
                for name, factory in capability_factories:
                    if not callable(factory) or iscoroutinefunction(factory):
                        raise TypeError(
                            "Capability factories must construct idle hooks synchronously."
                        )
                    value = factory(services, plugin.type, runtime)
                    if isawaitable(value):
                        if iscoroutine(value):
                            value.close()
                        raise TypeError(
                            "Capability factories must return idle hook records."
                        )
                    hooks.append((name, value))
                packages.compose_hooks[plugin.type] = partial(
                    compose_runtime_hooks, tuple(hooks), overrides=overrides
                )
            packages.bind(plugin.type, runtime)
            packages.runtimes[plugin.type] = cast(ItemRuntimePlugin, runtime)
    except BaseException:
        packages.dispose()
        raise
    return packages


ITEM_AUDIO_SOURCE_PROVIDERS: dict[str, AudioSourceProvider] = {
    plugin.type: plugin.audio_sources
    for plugin in ITEM_PLUGINS
    if plugin.audio_sources is not None
}
