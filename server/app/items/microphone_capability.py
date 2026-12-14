"""Make an item a microphone that plays people nearby on an audio channel.

While the item is switched on, everyone with voice permission within its
sensitivity distance is picked up, full at the microphone and fading to faint
at that distance; a solid wall between them blocks it. Behavior and priority
decide what the voices do to lower-priority audio on the channel, either
whenever the microphone is on or only while someone it picks up is speaking.
"""

from __future__ import annotations

from .capabilities import ItemCapability
from .channel_capability import (
    BEHAVIOR_OPTIONS,
    NO_CHANNEL,
    PRIORITY_RANGE,
    channel_behavior,
    channel_priority,
    channel_reference,
)
from .helpers import parse_bool_like_or_none
from ..protocol_models.items import WorldItem

ACTIVATIONS = ("while speaking", "while enabled")
MICROPHONE = {"microphone": True}


def is_microphone(item: WorldItem) -> bool:
    """Whether the item is set up as a microphone."""
    return item.params.get("microphone") is True


def microphone_capability() -> ItemCapability:
    """Pick up nearby talkers and play them on a channel while switched on."""

    def validate(item: WorldItem, params: dict) -> dict:
        def value(key: str) -> object:
            return params.get(key, item.params.get(key, defaults[key]))

        enabled = parse_bool_like_or_none(value("microphone"))
        if enabled is None:
            raise ValueError("Microphone must be on or off.")
        sensitivity = value("micSensitivity")
        if (
            isinstance(sensitivity, bool)
            or not isinstance(sensitivity, (int, float))
            or not 1 <= sensitivity <= 15
        ):
            raise ValueError("Sensitivity must be from 1 to 15 squares.")
        volume = value("micVolume")
        if (
            isinstance(volume, bool)
            or not isinstance(volume, (int, float))
            or not 0 <= volume <= 100
        ):
            raise ValueError("Pickup volume must be from 0 to 100 percent.")
        activation = value("micActivation")
        if activation not in ACTIVATIONS:
            raise ValueError("Activation must be while speaking or while enabled.")
        return {
            "microphone": enabled,
            "micChannel": channel_reference(value("micChannel"), "Microphone channel"),
            "micSensitivity": sensitivity,
            "micVolume": volume,
            "micBehavior": channel_behavior(
                value("micBehavior"), "Microphone behavior"
            ),
            "micActivation": activation,
            "micPriority": channel_priority(
                value("micPriority"), "Microphone priority"
            ),
        }

    defaults: dict[str, object] = {
        "microphone": False,
        "micChannel": "",
        "micSensitivity": 3,
        "micVolume": 100,
        "micBehavior": "mix",
        "micActivation": "while speaking",
        "micPriority": 5,
    }
    return ItemCapability(
        name="microphone",
        params=tuple(defaults),
        defaults=defaults,
        metadata={
            "microphone": {
                "label": "Microphone",
                "valueType": "boolean",
                "tooltip": "Make this item a microphone: while it is switched on, it picks up people nearby and plays them on a channel.",
            },
            "micChannel": {
                "label": "Microphone channel",
                "valueType": "list",
                "options": NO_CHANNEL,
                "visibleWhen": MICROPHONE,
                "tooltip": "The channel this microphone plays on.",
            },
            "micSensitivity": {
                "label": "Sensitivity",
                "valueType": "number",
                "range": {"min": 1, "max": 15, "step": 1},
                "visibleWhen": MICROPHONE,
                "tooltip": "How many squares away people are picked up, fading to faint at that distance.",
            },
            "micVolume": {
                "label": "Pickup volume",
                "valueType": "number",
                "range": {"min": 0, "max": 100, "step": 5},
                "visibleWhen": MICROPHONE,
                "tooltip": "How loud people picked up by this microphone play, as a percent.",
            },
            "micBehavior": {
                "label": "Microphone behavior",
                "valueType": "list",
                "options": BEHAVIOR_OPTIONS,
                "visibleWhen": MICROPHONE,
                "tooltip": "What voices on this microphone do to lower-priority audio on the channel.",
            },
            "micActivation": {
                "label": "Activation",
                "valueType": "list",
                "options": [
                    {
                        "id": "while speaking",
                        "label": "While speaking",
                        "tooltip": "Duck or interrupt only while someone it picks up is speaking, and for a second after.",
                    },
                    {
                        "id": "while enabled",
                        "label": "While enabled",
                        "tooltip": "Duck or interrupt the whole time the microphone is switched on.",
                    },
                ],
                "visibleWhen": {"microphone": True, "micBehavior": "!mix"},
                "tooltip": "When this microphone ducks or interrupts other audio.",
            },
            "micPriority": {
                "label": "Microphone priority",
                "valueType": "number",
                "range": PRIORITY_RANGE,
                "visibleWhen": MICROPHONE,
                "tooltip": "Audio with a higher priority ducks or interrupts lower-priority audio on the same channel, as its behavior says.",
            },
        },
        editable=tuple(defaults),
        validate=validate,
    )
