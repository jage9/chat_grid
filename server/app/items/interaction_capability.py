"""Shared private entry actions for server-authored item interactions."""

from collections.abc import Callable

from .capabilities import CapabilityActions, InteractionAction, ItemCapability
from ..item_types import ItemUseResult
from ..protocol_models.items import ItemInteractionAction, WorldItem


def interaction_capability(
    interact: InteractionAction,
    *,
    primary: str | None = None,
    secondary: str | None = None,
) -> ItemCapability:
    """Own interaction dispatch and only the entry actions explicitly requested.

    Domain callbacks retain opaque context, mutation rules and stale-content
    checks. Opening an interaction neither announces a second message nor plays
    the item's use sound.
    """

    def opener(
        action_id: str | None,
    ) -> Callable[[WorldItem, str], ItemUseResult] | None:
        if action_id is None:
            return None
        if not action_id.strip():
            raise ValueError("Interaction entry action IDs must be nonempty.")

        def open_interaction(item: WorldItem, nickname: str) -> ItemUseResult:
            return ItemUseResult(
                "",
                "",
                play_use_sound=False,
                interaction=interact(
                    item, ItemInteractionAction(id=action_id), None
                ).view,
            )

        return open_interaction

    return ItemCapability(
        name="interaction",
        actions=CapabilityActions(
            use_item=opener(primary),
            secondary_use_item=opener(secondary),
            interact=interact,
        ),
    )
