"""Receive an audio channel, or send this item's emitted sound to one.

Any emitter can be a channel output, playing the channel's audio through its
own range, direction, volume and effects alongside its own emitted sound. With
an emitted sound it can also be an input: what it plays goes to the channel,
and optionally keeps playing where it stands. Behavior and priority decide what
its sound does to lower-priority audio on the channel.
"""

from __future__ import annotations

from .capabilities import ItemCapability
from .helpers import parse_bool_like_or_none
from ..protocol_models.items import WorldItem

BEHAVIORS = ("mix", "duck", "interrupt")
BEHAVIOR_OPTIONS = [
    {
        "id": "mix",
        "label": "Mix",
        "tooltip": "Play alongside everything else on the channel.",
    },
    {
        "id": "duck",
        "label": "Duck",
        "tooltip": "Lower lower-priority audio on the channel while this plays.",
    },
    {
        "id": "interrupt",
        "label": "Interrupt",
        "tooltip": "Silence lower-priority audio on the channel while this plays; it resumes where it would have been.",
    },
]
PRIORITY_RANGE = {"min": 1, "max": 10, "step": 1}
SENDING = {"emitSound": "!", "channelSend": "!"}
#: The choice every channel field offers; the world's channels are added per item.
NO_CHANNEL = [{"id": "", "label": "None", "tooltip": "No channel."}]


def channel_reference(value: object, label: str) -> str:
    """A channel id an item or rule field names, or blank for none."""
    if not isinstance(value, str) or len(value) > 128:
        raise ValueError(f"{label} must name a channel.")
    return value.strip()


def channel_priority(value: object, label: str = "Channel priority") -> int:
    """A whole priority from 1 to 10."""
    if isinstance(value, bool) or not isinstance(value, (int, float)):
        raise ValueError(f"{label} must be a number from 1 to 10.")
    if value != int(value) or not 1 <= value <= 10:
        raise ValueError(f"{label} must be a whole number from 1 to 10.")
    return int(value)


def channel_behavior(value: object, label: str = "Channel behavior") -> str:
    """Mix, duck or interrupt."""
    if value not in BEHAVIORS:
        raise ValueError(f"{label} must be mix, duck or interrupt.")
    return str(value)


def channel_capability(*, default_priority: int = 1) -> ItemCapability:
    """Receive a channel, and send the emitted sound to one."""

    def validate(item: WorldItem, params: dict) -> dict:
        def value(key: str) -> object:
            return params.get(key, item.params.get(key, defaults[key]))

        local = parse_bool_like_or_none(value("channelLocal"))
        if local is None:
            raise ValueError("Play locally must be on or off.")
        return {
            "channelReceive": channel_reference(
                value("channelReceive"), "Receive channel"
            ),
            "channelSend": channel_reference(value("channelSend"), "Send to channel"),
            "channelLocal": local,
            "channelBehavior": channel_behavior(value("channelBehavior")),
            "channelPriority": channel_priority(value("channelPriority")),
        }

    defaults: dict[str, object] = {
        "channelReceive": "",
        "channelSend": "",
        "channelLocal": True,
        "channelBehavior": "mix",
        "channelPriority": default_priority,
    }
    return ItemCapability(
        name="channel",
        params=tuple(defaults),
        defaults=defaults,
        metadata={
            "channelReceive": {
                "label": "Receive channel",
                "valueType": "list",
                "options": NO_CHANNEL,
                "tooltip": "Also play a channel's audio from this item, with its own range, direction, volume and effects, alongside its emitted sound.",
            },
            "channelSend": {
                "label": "Send to channel",
                "valueType": "list",
                "options": NO_CHANNEL,
                "visibleWhen": {"emitSound": "!"},
                "tooltip": "Send this item's emitted sound to a channel, so every item and region playing the channel plays it too.",
            },
            "channelLocal": {
                "label": "Play locally",
                "valueType": "boolean",
                "visibleWhen": SENDING,
                "tooltip": "Keep playing the emitted sound from this item too while it sends it to the channel.",
            },
            "channelBehavior": {
                "label": "Channel behavior",
                "valueType": "list",
                "options": BEHAVIOR_OPTIONS,
                "visibleWhen": SENDING,
                "tooltip": "What this item's sound does to lower-priority audio on the channel while it plays.",
            },
            "channelPriority": {
                "label": "Channel priority",
                "valueType": "number",
                "range": PRIORITY_RANGE,
                "visibleWhen": SENDING,
                "tooltip": "Audio with a higher priority ducks or interrupts lower-priority audio on the same channel, as its behavior says.",
            },
        },
        editable=tuple(defaults),
        validate=validate,
    )
