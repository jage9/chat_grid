"""World Builder projection and field validation for audio channels."""

from __future__ import annotations

from copy import deepcopy
from typing import Protocol

from .builder_authoring import revision
from .builder_catalog import builder_catalog
from .channel_service import ChannelError
from .protocol_models.common import BuilderProjection
from .protocol_models.spaces import AudioChannel
from .property_controls import (
    display_value,
    field_visible,
    resolve_adjustment,
    validate_field_value,
)
from .region_service import RegionService


class ChannelEditorServices(Protocol):
    """The named regions a channel's region output can choose from."""

    @property
    def region_service(self) -> RegionService: ...


def region_options(regions: RegionService) -> list[dict[str, str]]:
    """Named regions by name, for a channel's region output."""
    return [{"id": "", "label": "None"}] + [
        {"id": region.id, "label": region.name}
        for region in sorted(
            regions.regions.values(), key=lambda r: (r.name.casefold(), r.id)
        )
    ]


def project(
    services: ChannelEditorServices, channel: AudioChannel
) -> BuilderProjection:
    """Ordered controls with live values, showing only those that apply."""
    values = channel.model_dump(exclude={"editor", "listEntry"})
    fields = []
    for row in deepcopy(builder_catalog([])["channel"]):
        if row.get("context") in {"draft", "list"}:
            continue
        if not field_visible(values, row.get("visibleWhen", {})):
            continue
        key = row["id"]
        if key == "region":
            row["options"] = region_options(services.region_service)
            if channel.region not in services.region_service.regions:
                row["value"] = ""
                row["displayValue"] = "None"
                fields.append(row)
                continue
        if key in values:
            row["value"] = values[key]
        if key == "delete":
            row["confirmation"] = f"Delete {channel.name}?"
        fields.append(row)
    return BuilderProjection(revision=revision(channel), fields=fields)


def public_entity(
    services: ChannelEditorServices, channel: AudioChannel
) -> AudioChannel:
    """Attach the editor and list text without changing the stored channel."""
    return channel.model_copy(
        update={
            "editor": project(services, channel),
            "listEntry": {
                "id": channel.id,
                "label": f"{channel.name}, {channel.volume} percent",
                "tooltip": "Edit this channel's name, volume and region output.",
            },
        }
    )


def check_revision(channel: AudioChannel, expected: str | None) -> None:
    """Reject an edit based on another version of the channel."""
    if expected != revision(channel):
        raise ChannelError("Channel changed. Review and retry.")


def set_field(
    services: ChannelEditorServices,
    channel: AudioChannel,
    field: str,
    value: object,
    expected: str | None,
    operation: str | None = None,
) -> dict[str, object]:
    """Validate one field against the channel's current controls."""
    check_revision(channel, expected)
    row = next(
        (row for row in project(services, channel).fields if row["id"] == field), None
    )
    if row is None or row.get("executor"):
        raise ChannelError("This property is not currently editable.")
    if operation is not None:
        value = resolve_adjustment(row.get("value"), row, operation)
    validate_field_value(row, value, error=ChannelError)
    return {field: value.strip() if isinstance(value, str) else value}


def accepted_value(
    services: ChannelEditorServices, channel: AudioChannel, field: str
) -> str:
    """The accepted value as the editor reads it."""
    row = next(row for row in project(services, channel).fields if row["id"] == field)
    return str(row.get("displayValue") or display_value(row.get("value", ""), row))
