"""Project ordered editable item fields and resolve edits against live world state."""

from __future__ import annotations

from typing import TYPE_CHECKING, Any, cast
import math
import re

from .item_catalog import (
    ITEM_TYPE_EDITABLE_PROPERTIES,
    ITEM_TYPE_PROPERTY_METADATA,
    get_item_global_properties,
)
from .item_geometry import ITEM_DIMENSIONS, item_bounds
from .item_definitions import COPY_MODE_LABELS, editor_rows as definition_rows
from .protocol_models.items import ItemFieldEdit, WorldItem
from .property_controls import (
    field_visible as _visible,
    resolve_adjustment,
    stepped_number,
    validate_field_value,
)
from .item_geometry import supports_dimensions
from .item_type_handlers import get_item_type_handler
from .items.rules_capability import RULE_PARAMS
from .item_protection import editor_rows as protection_rows
from .item_stacks import editor_rows as stack_rows

if TYPE_CHECKING:
    from .channel_service import ChannelService
    from .sound_library import SoundLibrary


#: Item fields that choose an audio channel, offered from the world's channels.
CHANNEL_FIELDS = ("channelReceive", "channelSend", "micChannel")


def editor_fields(
    item: WorldItem,
    sound_library: SoundLibrary | None = None,
    channels: ChannelService | None = None,
) -> list[dict]:
    """Project current raw values; clients can reuse metadata from the welcome catalog."""
    values = {
        **get_item_global_properties(item.type),
        **item.params,
        "title": item.title,
    }
    if supports_dimensions(item):
        bounds = item_bounds(item)
        for (key, _, _), start, end in zip(ITEM_DIMENSIONS, bounds[:3], bounds[3:]):
            values[key] = end - start + 1
    metadata: dict[str, dict[str, Any]] = ITEM_TYPE_PROPERTY_METADATA.get(item.type, {})
    rows = []
    for key in ITEM_TYPE_EDITABLE_PROPERTIES.get(item.type, ()):
        if key == "useSoundSelection":
            reference = str(values.get("useSound", "")).strip()
            sound = (
                sound_library.find(reference[6:])
                if sound_library and reference.startswith("sound:")
                else None
            )
            if sound is None or sound.kind != "playlist":
                continue
        if _visible(values, metadata.get(key, {}).get("visibleWhen", {})):
            value = values.get(key, "")
            if key == "emitEffects":
                value = len(value)
            elif isinstance(value, list):
                value = ",".join(str(entry) for entry in value)
            row: dict[str, Any] = {"id": key, "value": value}
            if key in CHANNEL_FIELDS and channels is not None:
                row["metadata"] = {
                    **metadata.get(key, {}),
                    "options": channels.options(),
                }
            rows.append(row)
    # Shown variables read right after the description, or the title without one.
    ids = [row["id"] for row in rows]
    anchor = "description" if "description" in ids else "title"
    at = ids.index(anchor) + 1 if anchor in ids else len(rows)
    return (
        rows[:at]
        + _variable_fields(item)
        + rows[at:]
        + stack_rows(item)
        + definition_rows(item)
        + protection_rows(item)
    )


def _variable_fields(item: WorldItem) -> list[dict]:
    """Rule variables marked Show in properties, edited like the type's own fields."""
    from .item_rules.model import current_values, variable_row

    values = current_values(item)
    rows = []
    for entry in item.params.get("ruleVariables", []):
        if not entry.get("shown"):
            continue
        metadata = {
            key: value for key, value in variable_row(entry).items() if key != "id"
        }
        metadata["label"] = spoken_field_name(entry["name"])
        metadata["tooltip"] = "A value this item's rules use. Rules can change it too."
        rows.append(
            {
                "id": f"var:{entry['name']}",
                "value": values[entry["name"]],
                "metadata": metadata,
            }
        )
    return rows


def spoken_field_name(key: str) -> str:
    """Read a camelCase key as words, as the web app does for unlabeled fields."""
    return re.sub(r"([a-z0-9])([A-Z])", r"\1 \2", key).lower()


def switch_keys(item_type: str) -> tuple[str, ...]:
    """Return the editable switches that rules on this type can use."""
    metadata = ITEM_TYPE_PROPERTY_METADATA[item_type]
    return tuple(
        key
        for key in ITEM_TYPE_EDITABLE_PROPERTIES[item_type]
        if metadata.get(key, {}).get("valueType") == "boolean"
    )


def switch_fields(item: WorldItem) -> list[dict[str, str]]:
    """The item's editable on/off settings, as choices for a rule that switches one."""
    metadata = ITEM_TYPE_PROPERTY_METADATA[item.type]
    return [
        {"id": key, "label": str(metadata[key].get("label") or spoken_field_name(key))}
        for key in switch_keys(item.type)
    ]


def display_value(value: Any) -> str:
    """Format a canonical field value identically for every client."""
    if value is None or value == "":
        return "none"
    if isinstance(value, bool):
        return "on" if value else "off"
    if isinstance(value, float) and value.is_integer():
        return str(int(value))
    if isinstance(value, list):
        return ",".join(display_value(entry) for entry in value)
    return str(value)


def projected_editor_fields(
    item: WorldItem,
    display: dict[str, str],
    sound_library: SoundLibrary | None = None,
    channels: ChannelService | None = None,
) -> list[dict]:
    """Attach canonical display values to the editable field order."""
    return [
        {
            **row,
            "displayValue": display.get(
                row["id"],
                COPY_MODE_LABELS[row["value"]]
                if row["id"] == "copyMode"
                else display_value(row["value"]),
            ),
        }
        for row in editor_fields(item, sound_library, channels)
    ]


def inspect_fields(
    item: WorldItem,
    display: dict[str, str],
    sound_library: SoundLibrary | None = None,
    channels: ChannelService | None = None,
) -> list[dict]:
    """Project the ordered visible inspection rows without client item rules."""
    globals_ = get_item_global_properties(item.type)
    editable = editor_fields(item, sound_library, channels)
    values = {
        **globals_,
        **item.params,
        "title": item.title,
        **{row["id"]: row["value"] for row in editable if "metadata" in row},
    }
    metadata: dict[str, dict[str, Any]] = ITEM_TYPE_PROPERTY_METADATA.get(item.type, {})
    keys = ["type", *(row["id"] for row in editable)]
    keys.extend(
        (
            "x",
            "y",
            "z",
            "carrierId",
            "version",
            "createdBy",
            "updatedBy",
            "createdAt",
            "updatedAt",
            "capabilities",
            "useSound",
            "emitSound",
        )
    )
    keys.extend(get_item_type_handler(item.type).inspect_properties)
    keys.extend(key for key in sorted(item.params) if key not in RULE_PARAMS)
    keys.extend(sorted(globals_))
    keys.extend(display)
    return [
        {"id": key, "displayValue": display.get(key, display_value(values.get(key)))}
        for key in dict.fromkeys(keys)
        if _visible(values, metadata.get(key, {}).get("visibleWhen", {}))
    ]


def resolve_edit(
    item: WorldItem,
    edit: ItemFieldEdit,
    sound_library: SoundLibrary | None = None,
    channels: ChannelService | None = None,
) -> str | bool | int | float:
    """Resolve one visible field before the ordinary item validators and mutation run."""
    rows = editor_fields(item, sound_library, channels)
    field = next((row for row in rows if row["id"] == edit.field), None)
    if field is None and edit.field.startswith("var:"):
        # A variable's field, like its name, matches whatever its capitals.
        field = next(
            (r for r in rows if r["id"].casefold() == edit.field.casefold()), None
        )
    if field is None:
        raise ValueError("This field is no longer editable.")
    metadata: dict[str, Any] = field.get("metadata") or ITEM_TYPE_PROPERTY_METADATA[
        item.type
    ].get(edit.field, {})
    if edit.field == "emitEffects":
        raise ValueError("Open the Effects menu to change this chain.")
    current = field["value"]
    kind = metadata.get("valueType", "text")
    if edit.operation == "set":
        if edit.expectedVersion != item.version:
            raise ValueError("Item changed. Review and retry.")
        value = edit.value
        if value is None:
            raise ValueError("Invalid item field value.")
        row = {"id": edit.field, "valueType": kind, **metadata}
        if kind == "number":
            # Item number controls normalize fractions to the projected step.
            validate_field_value(
                {
                    **row,
                    "valueType": "decimal",
                    "range": {
                        "min": -math.inf,
                        "max": math.inf,
                        **metadata.get("range", {}),
                    },
                },
                value,
            )
            return stepped_number(cast(int | float, value), metadata.get("range", {}))
        row.setdefault("maxLength", math.inf)
        validate_field_value(row, value)
        return value
    return resolve_adjustment(current, metadata, edit.operation)
