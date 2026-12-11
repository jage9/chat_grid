"""Shared authored item data and revisioned effective values for linked instances."""

from __future__ import annotations

import uuid
from copy import deepcopy
from functools import cached_property

from pydantic import BaseModel, Field, StrictInt

from .item_catalog import get_item_definition
from .item_geometry import END_COORDINATES
from .item_rules.model import remap_item_references, rule_item_references
from .item_type_handlers import get_item_type_handler
from .items.registry import ITEM_MODULES
from .protocol_models.items import WorldItem

COPY_MODE_LABELS = {
    "default": "Default",
    "linked": "Linked",
    "independent": "Independent",
}


class ItemDefinition(BaseModel):
    """Authored data shared by any number of items, with an independent owner."""

    id: str = Field(min_length=1)
    revision: int = Field(ge=1)
    ownerId: str = Field(min_length=1)
    type: str = Field(min_length=1)
    title: str
    params: dict
    offsets: tuple[StrictInt | None, StrictInt | None, StrictInt | None]

    @classmethod
    def from_item(cls, item: WorldItem) -> ItemDefinition:
        """Capture a new definition without capturing any instance-owned state."""
        return cls(
            id=str(uuid.uuid4()),
            revision=1,
            ownerId=item.createdBy,
            type=item.type,
            **_authored_values(item),
        )

    def revised(self, item: WorldItem, fields: set[str]) -> ItemDefinition:
        """Capture one accepted authoring edit using the existing id and owner."""
        values = _authored_values(item, self.item_references)
        if "rules" not in fields and "rules" in self.params:
            values["params"]["rules"] = self.params["rules"]
        return ItemDefinition(
            id=self.id,
            revision=self.revision + 1,
            ownerId=self.ownerId,
            type=self.type,
            **values,
        )

    @cached_property
    def item_references(self) -> set[str]:
        """Cache the item ids named by rules for this definition revision."""
        return rule_item_references(self.params.get("rules", []))


def _authored_values(item: WorldItem, current_refs: set[str] | None = None) -> dict:
    params = deepcopy(
        {k: v for k, v in item.params.items() if k not in _local_keys(item)}
    )
    if item.definitionRefs:
        snapshot = item.model_copy(update={"params": params})
        inverse = {v: k for k, v in item.definitionRefs.items()}
        if current_refs:
            inverse.update(
                {v: k for k, v in item.definitionRefs.items() if k in current_refs}
            )
        remap_item_references(snapshot, inverse)
    return {
        "title": item.title,
        "params": params,
        "offsets": tuple(
            endpoint - start if endpoint is not None else None
            for field, start in zip(END_COORDINATES, (item.x, item.y, item.z))
            for endpoint in (getattr(item, field),)
        ),
    }


def _local_keys(item: WorldItem) -> tuple[str, ...]:
    return getattr(ITEM_MODULES[item.type], "INSTANCE_PARAMS", ())


def instance_params(item: WorldItem) -> dict:
    """Return the parameters that belong exclusively to this item instance."""
    return {key: item.params[key] for key in _local_keys(item) if key in item.params}


def local_params(item: WorldItem, definition: ItemDefinition) -> dict:
    """Return saved local data and overrides made by runtime Switch actions."""
    return {
        **instance_params(item),
        **{
            key: value
            for key, value in item.params.items()
            if type(value) is bool
            and type(definition.params.get(key)) is bool
            and value != definition.params[key]
        },
    }


def normalize_definition(item: WorldItem, definition: ItemDefinition) -> ItemDefinition:
    """Validate a saved definition once through the ordinary type authoring rules."""
    local = _local_keys(item)
    if any(key in definition.params for key in local):
        raise ValueError("An item definition contains instance-local parameters.")
    defaults = get_item_definition(item.type).default_params
    params = deepcopy({**defaults, **definition.params})
    candidate = item.model_copy(update={"params": params})
    params = get_item_type_handler(item.type).validate_update(
        candidate, deepcopy(params)
    )
    return definition.model_copy(
        update={"params": {k: v for k, v in params.items() if k not in local}}
    )


def validate_local_params(
    item: WorldItem, definition: ItemDefinition, values: dict
) -> dict:
    """Require saved instance params to belong to that type or be switch state."""
    for key, value in values.items():
        if key not in _local_keys(item) and not (
            type(value) is bool and type(definition.params.get(key)) is bool
        ):
            raise ValueError("A linked item stores an unexpected property override.")
    return values


def bind(
    item: WorldItem, definition: ItemDefinition, *, local: dict | None = None
) -> None:
    """Resolve effective properties once for a definition revision.

    Nested authored values are shared. Only rules with instance-specific target
    ids need a private projection, and instance state always stays on the item.
    """
    item.definitionId = definition.id
    item.definitionRevision = definition.revision
    item.title = definition.title
    item.params = {
        **definition.params,
        **(instance_params(item) if local is None else local),
    }
    if item.definitionRefs and definition.item_references.intersection(
        item.definitionRefs
    ):
        item.params["rules"] = deepcopy(item.params["rules"])
        remap_item_references(item, item.definitionRefs)
    for field, start, offset in zip(
        END_COORDINATES, (item.x, item.y, item.z), definition.offsets
    ):
        setattr(item, field, start + offset if offset is not None else None)


def editor_rows(item: WorldItem) -> list[dict]:
    """Project issuance mode and the way to detach a linked instance."""
    label = "Issued copy mode"
    tooltip = "Choose how new copies issued by rules get their authored properties."
    if item.definitionId is not None:
        label = "Linked definition and issued copy mode"
        tooltip = (
            "This item shares its authored properties. Choose Independent to detach it."
        )
    return [
        {
            "id": "copyMode",
            "value": item.copyMode,
            "metadata": {
                "label": label,
                "tooltip": tooltip,
                "valueType": "list",
                "options": [
                    {
                        "id": "default",
                        "label": "Default",
                        "tooltip": "Link stackable rewards. Issue other items independently.",
                    },
                    {
                        "id": "linked",
                        "label": "Linked",
                        "tooltip": "Use the same authored definition for this source and its new issued copies.",
                    },
                    {
                        "id": "independent",
                        "label": "Independent",
                        "tooltip": "Keep this item's own authored properties and make independent issued copies.",
                    },
                ],
            },
        }
    ]
