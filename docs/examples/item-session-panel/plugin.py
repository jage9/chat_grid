"""Open a package-owned mode through the ordinary authorized use action."""

from ....item_types import ItemUseResult
from ....protocol_models.items import ItemInteractionView, WorldItem
from ..plugin_helpers import build_item_module
from . import definition


def use_item(item: WorldItem, nickname: str) -> ItemUseResult:
    """Send only the operator a readout tied to the current item session."""
    return ItemUseResult(
        "",
        "",
        interaction=ItemInteractionView(
            id="location",
            kind="list",
            title=item.title,
            message=f"Panel location: {item.x}, {item.y}, {item.z}.",
            sessionKind="item:display_panel/readout",
        ),
    )


ITEM_TYPE_PLUGIN = {
    "type": "display_panel",
    "order": 95,
    "module": build_item_module(
        definition, validate_update=lambda item, params: {}, use_item=use_item
    ),
}
