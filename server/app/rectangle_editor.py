"""Server projections and semantic field validation for platforms and regions."""

from copy import deepcopy
from typing import Protocol, TypeVar, cast

from .builder_authoring import revision
from .structure_service import StructureError
from .builder_catalog import builder_catalog
from .builder_list import with_list_entry
from .protocol_models.common import BuilderProjection, COORDINATE_LIMIT
from .protocol_models.spaces import NamedRegion, Platform
from .property_controls import display_value, resolve_adjustment, validate_field_value

from .platform_service import PlatformService

Rectangle = TypeVar("Rectangle", Platform, NamedRegion)


class RectangleServices(Protocol):
    """Only the platform catalog is required to project rectangle controls."""

    @property
    def platform_service(self) -> PlatformService: ...


def new_platform_draft(
    services: "RectangleServices", x: int, y: int, z: int
) -> tuple[dict, list[dict]]:
    """Choose the initial platform placement and defaults for every client."""
    fields = [
        row
        for row in deepcopy(
            builder_catalog(services.platform_service.footstep_sets)["platform"]
        )
        if row.get("context") not in {"list", "existing"}
    ]
    values = {row["id"]: row["default"] for row in fields if "default" in row}
    values.update(startX=x, endX=x, startY=y, endY=y, z=z)
    for row in fields:
        if row["id"] in values:
            row["value"] = values[row["id"]]
    return values, fields


def project(
    services: "RectangleServices", entity: Platform | NamedRegion
) -> BuilderProjection:
    """Project ordered controls with live values, choices and geometry limits."""
    kind = "platform" if isinstance(entity, Platform) else "region"
    fields = []
    values = entity.model_dump(exclude={"editor", "listEntry"})
    for row in deepcopy(builder_catalog(services.platform_service.footstep_sets)[kind]):
        if row.get("context") in {"draft", "list"}:
            continue
        key = row["id"]
        if row.get("valueType") == "effects":
            row["value"] = len(entity.effects)
            row["displayValue"] = f"{len(entity.effects)} effect" + (
                "s" if len(entity.effects) != 1 else ""
            )
        elif key in values and row.get("valueType") != "action":
            row["value"] = values[key]
        if key == "delete":
            row["confirmation"] = f"Delete {entity.name}?"
            if isinstance(entity, Platform):
                row["confirmation"] += (
                    " People on it move to 0, 0, 0, or the lowest corner of the first remaining platform."
                )
        if kind == "region" and key in {"startX", "startY", "startZ"}:
            row["range"]["max"] = values["end" + key[-1]]
        elif kind == "region" and key in {"endX", "endY", "endZ"}:
            row["range"]["min"] = values["start" + key[-1]]
        elif key in {"slideX", "slideY", "slideZ"}:
            start, end = values["start" + key[-1]], values["end" + key[-1]]
            row["value"] = start
            row["displayValue"] = f"{start} to {end}"
            row["range"].update(max=COORDINATE_LIMIT - (end - start))
        fields.append(row)
    return BuilderProjection(
        revision=revision(entity),
        fields=fields,
    )


def public_entity(services: "RectangleServices", entity: Rectangle) -> Rectangle:
    """Attach transient metadata without changing live or persisted geometry."""
    return with_list_entry(
        entity.model_copy(update={"editor": project(services, entity)})
    )


def check_revision(entity: Platform | NamedRegion, expected: str | None) -> None:
    """Reject an edit based on another version of the selected rectangle."""
    if expected != revision(entity):
        title = "Platform" if isinstance(entity, Platform) else "Region"
        raise ValueError(f"{title} changed. Review and retry.")


def set_field(
    services: "RectangleServices",
    entity: Platform | NamedRegion,
    field: str,
    value: object,
    expected: str | None,
    operation: str | None = None,
) -> dict:
    """Validate a semantic field and translate geometry using the current rectangle."""
    projection = project(services, entity)
    check_revision(entity, expected)
    row = next((row for row in projection.fields if row["id"] == field), None)
    if row is None:
        raise ValueError("This property is not currently editable.")
    if operation is not None:
        value = resolve_adjustment(row.get("value"), row, operation)
    validate_field_value(row, value, error=StructureError)
    if field in {"slideX", "slideY", "slideZ"}:
        axis = field[-1]
        start, end = getattr(entity, "start" + axis), getattr(entity, "end" + axis)
        return {
            "start" + axis: value,
            "end" + axis: int(cast(int, value)) + end - start,
        }
    return {field: value.strip() if isinstance(value, str) else value}


def accepted_field_value(
    services: "RectangleServices",
    entity: Platform | NamedRegion,
    field: str,
    requested: object,
) -> str:
    """Format the accepted canonical value, including normalized platform corners."""
    projection = project(services, entity)
    row = next(row for row in projection.fields if row["id"] == field)
    value = getattr(entity, field)
    if (
        isinstance(entity, Platform)
        and field in {"startX", "startY", "endX", "endY"}
        and requested != value
    ):
        axis = field[-1]
        return f"{getattr(entity, 'start' + axis)} to {getattr(entity, 'end' + axis)}"
    return display_value(value, row)
