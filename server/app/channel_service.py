"""Server-authoritative audio channels and their persistence.

A channel is only a named destination with a volume and an optional region
output. Which items send to it or play it lives on those items; routing and
mixing live in ``channel_routing``.
"""

from __future__ import annotations

from collections.abc import Mapping
import json
import logging
from pathlib import Path
import uuid

from pydantic import ValidationError

from .protocol_models.spaces import AudioChannel
from .state_files import read_state_text, set_aside_unreadable, write_json_atomic

LOGGER = logging.getLogger("chgrid.server.channels")

EDITABLE = {"name", "volume", "regionOutput", "region", "outside"}


class ChannelError(ValueError):
    """Describe a rejected channel edit or saved dataset."""


class ChannelService:
    """Own the world's audio channels, validation and durable persistence."""

    def __init__(self, *, state_file: Path | None) -> None:
        """Load channels from the configured world dataset."""
        self.state_file = state_file
        self.channels: dict[str, AudioChannel] = {}
        self.load_state()

    def add(self, name: str = "Channel") -> AudioChannel:
        """Create a channel with a name unique among the world's channels."""
        base, number = name.strip() or "Channel", 1
        taken = {channel.name.casefold() for channel in self.channels.values()}
        candidate = base
        while candidate.casefold() in taken:
            number += 1
            candidate = f"{base} {number}"
        channel = AudioChannel(id=uuid.uuid4().hex, name=candidate)
        self.channels[channel.id] = channel
        return channel

    def update_properties(
        self, channel_id: str, values: Mapping[str, object]
    ) -> AudioChannel:
        """Apply validated editor fields to one channel."""
        current = self.get(channel_id)
        if not values or not set(values) <= EDITABLE:
            raise ChannelError("Unknown channel property.")
        try:
            updated = AudioChannel.model_validate(
                {**current.model_dump(exclude={"editor", "listEntry"}), **values}
            )
        except ValidationError as exc:
            errors = exc.errors()
            raise ChannelError(
                str(errors[0].get("msg")) if errors else "Invalid channel."
            ) from exc
        self.channels[channel_id] = updated
        return updated

    def remove(self, channel_id: str) -> AudioChannel:
        """Remove one channel; items still naming it are listed in World issues."""
        return self.channels.pop(self.get(channel_id).id)

    def get(self, channel_id: str) -> AudioChannel:
        """Return one channel or raise a mutation-friendly error."""
        channel = self.channels.get(channel_id)
        if channel is None:
            raise ChannelError("Channel not found.")
        return channel

    def find(self, channel_id: object) -> AudioChannel | None:
        """Return the channel an item field names, or None."""
        return self.channels.get(channel_id) if isinstance(channel_id, str) else None

    def options(self) -> list[dict[str, str]]:
        """Choices for item and rule fields that pick a channel, by name."""
        return [{"id": "", "label": "None"}] + [
            {"id": channel.id, "label": channel.name}
            for channel in sorted(
                self.channels.values(), key=lambda c: (c.name.casefold(), c.id)
            )
        ]

    def dump_state(self) -> list[dict]:
        """Encode the durable dataset used by live saves and checkpoints."""
        return [
            channel.model_dump(mode="json", exclude={"editor", "listEntry"})
            for channel in self.channels.values()
        ]

    def restore_state(self, raw: object) -> None:
        """Validate a complete dataset before replacing the live channels."""
        if not isinstance(raw, list):
            raise ChannelError("Channel state must be a list.")
        loaded: dict[str, AudioChannel] = {}
        for entry in raw:
            channel = AudioChannel.model_validate(entry)
            if channel.id in loaded:
                raise ChannelError(f"Duplicate channel id: {channel.id}")
            loaded[channel.id] = channel
        self.channels = loaded

    def save_state(self) -> None:
        """Atomically persist all channels to the configured state file."""
        if self.state_file is None:
            return
        try:
            write_json_atomic(self.state_file, self.dump_state())
        except Exception as exc:
            LOGGER.warning("failed to persist channels to %s: %s", self.state_file, exc)

    def load_state(self) -> None:
        """Load a complete valid channel list or preserve its unreadable source."""
        if self.state_file is None:
            return
        try:
            text = read_state_text(self.state_file)
            if text is None:
                return
            self.restore_state(json.loads(text))
            LOGGER.info(
                "loaded %d channels from %s", len(self.channels), self.state_file
            )
        except Exception as exc:
            if not set_aside_unreadable(self.state_file, exc):
                self.state_file = None
