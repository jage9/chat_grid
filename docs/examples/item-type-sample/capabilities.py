"""A reusable message action composed with the standard audio emitter."""

from ....item_types import ItemUseResult
from ....items.capabilities import ItemCapability


def validate_message(item, params):
    """Keep a short message in the capability's owned persisted state."""
    message = params.get("message", item.params.get("message", ""))
    if not isinstance(message, str) or len(message) > 160:
        raise ValueError("Message must contain at most 160 characters.")
    return {"message": message.strip()}


def read_message(item, nickname, clock_formatter):
    """Expose the shared message as this item's secondary action."""
    return ItemUseResult(self_message=item.params.get("message", ""), others_message="")


MESSAGE = ItemCapability(
    name="message",
    defaults={"message": "Counter ready."},
    editable=("message",),
    metadata={"message": {"valueType": "text", "label": "Message", "maxLength": 160}},
    validate=validate_message,
    actions={"secondary_use_item": read_message},
)
