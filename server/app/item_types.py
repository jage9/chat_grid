"""Shared item behavior types used by per-item modules and registry."""

from __future__ import annotations

from dataclasses import dataclass
from collections.abc import Callable, Mapping
from typing import Any, TYPE_CHECKING

from .protocol_models.items import ItemInteractionAction, ItemInteractionView, WorldItem

if TYPE_CHECKING:
    from .platform_service import PlatformService

Hydrate = Callable[[WorldItem, Mapping[str, Any], "PlatformService | None"], None]
HydratePlacement = Callable[[WorldItem, "PlatformService | None"], None]


@dataclass(frozen=True)
class LegacySoundLink:
    """An authored URL field that can be linked to a durable catalog resource."""

    parameter: str
    id_prefix: str
    title: Callable[[Mapping[str, Any]], str]


@dataclass(frozen=True)
class ItemUseResult:
    """Result payload for a successful item use action."""

    self_message: str
    others_message: str
    updated_params: dict | None = None
    delayed_self_message: str | None = None
    delayed_others_message: str | None = None
    teleport_destination: tuple[int, int, int] | None = None
    play_use_sound: bool = True
    interaction: ItemInteractionView | None = None
    result_text: str | None = None


@dataclass(frozen=True)
class ItemTypeHandler:
    """Validation and use handlers for one item type."""

    validate_update: Callable[[WorldItem, dict], dict]
    use: Callable[[WorldItem, str], ItemUseResult]
    project_display: Callable[[WorldItem], dict[str, str]] | None = None
    interact: (
        Callable[[WorldItem, ItemInteractionAction, str | None], ItemInteractionResult]
        | None
    ) = None
    secondary_use: Callable[[WorldItem, str], ItemUseResult] | None = None
    hydrate: Hydrate | None = None
    hydrate_placement: HydratePlacement | None = None
    occupied_elevations: Callable[[WorldItem], tuple[int, ...]] | None = None
    variable_bounds: bool = False
    inspect_properties: tuple[str, ...] = ()
    legacy_sound_link: LegacySoundLink | None = None


@dataclass(frozen=True)
class ItemInteractionResult:
    """A plugin's presentation and optional validated mutation."""

    view: ItemInteractionView
    message: str = ""
    updated_params: dict | None = None
    play_use_sound: bool = False
