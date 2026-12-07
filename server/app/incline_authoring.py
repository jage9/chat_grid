"""Server-owned incline field projections and stateless authoring previews.

Height change is stored as signed whole tenths and presented as a decimal,
so previews and edits never accumulate floating-point drift.
"""

from collections.abc import Callable
from copy import deepcopy
from decimal import Decimal
from typing import Mapping

from pydantic import ValidationError

from .builder_catalog import builder_catalog
from .entity_authoring import AuthoredKind, draft_values
from .incline_service import InclineError, InclineService
from .protocol_models.builder import (
    InclineActionResultPacket,
    InclineAuthoringResultPacket,
    InclineRemovePacket,
    InclineUpsertPacket,
)
from .protocol_models.common import CARDINAL_VECTORS, COORDINATE_LIMIT
from .protocol_models.spaces import Incline
from .property_controls import resolve_adjustment, stepped_number


def _tenths(value: int) -> int | float:
    """Present whole tenths as the shortest exact decimal number."""
    amount = Decimal(value) / 10
    return int(amount) if amount == amount.to_integral_value() else float(amount)


def candidate(values: Mapping[str, object]) -> Incline:
    """Validate field types and limits without requiring platform support."""
    values = dict(values)
    values.pop("sortKey", None)
    values.pop("listEntry", None)
    if isinstance(values.get("name"), str):
        values["name"] = str(values["name"]).strip()
    try:
        return Incline.model_validate({**values, "id": "draft"})
    except ValidationError as exc:
        raise InclineError(
            exc.errors()[0]["msg"].removeprefix("Value error, ")
        ) from exc


def new_draft(x: int, y: int, z: int) -> Incline:
    """Seed a draft whose starting endpoint is the builder's square."""
    rows = {row["id"]: row for row in builder_catalog([])["incline"]}
    length = rows["length"]["default"]
    return candidate(
        dict(
            name=rows["name"]["default"],
            startX=x,
            startY=y,
            startZ=z,
            direction="east" if x + length <= COORDINATE_LIMIT else "west",
            length=length,
            stepLengthTenths=10,
            heightChangeTenths=round(
                Decimal(str(rows["heightChange"]["default"])) * 10
            ),
            travelTimeMs=rows["travelTimeMs"]["default"],
            entryEnds=rows["entryEnds"]["default"],
        )
    )


def project(incline: Incline, *, existing: bool) -> list[dict]:
    """Return ordered generic fields with authoritative values and labels."""
    values: dict[str, object] = {
        **draft_values(incline),
        "heightChange": _tenths(incline.heightChangeTenths),
        "stepLength": _tenths(incline.stepLengthTenths),
    }
    context = "existing" if existing else "draft"
    result = []
    for row in deepcopy(builder_catalog([])["incline"]):
        if row.get("context") not in (None, context):
            continue
        field = row["id"]
        if field in values:
            row["value"] = values[field]
        if field == "endPoint":
            row["displayValue"] = (
                f"{_tenths(incline.endXTenths)}, {_tenths(incline.endYTenths)}, {_tenths(incline.end_tenths)}"
            )
        elif field == "delete":
            row["confirmation"] = f"Delete {incline.name}?"
        result.append(row)
    return result


def set_field(
    incline: Incline,
    field: str | None,
    value: object,
    operation: str | None = None,
) -> Incline:
    """Apply one scalar field, resolving relative steps on the projected value."""
    rows = {row["id"]: row for row in project(incline, existing=False)}
    row = rows.get(field or "")
    if row is None or "valueType" not in row:
        raise InclineError("Unknown incline property.")
    if row["valueType"] == "readonly":
        raise InclineError(f"{row['label']} is calculated and cannot be set.")
    if operation is not None:
        try:
            value = resolve_adjustment(row["value"], row, operation)
        except ValueError as exc:
            raise InclineError(str(exc)) from exc
        if field == "heightChange" and value == 0:
            value = -0.1 if operation in {"previous", "pageDown"} else 0.1
    values = draft_values(incline)
    if row["valueType"] == "number":
        if isinstance(value, bool) or not isinstance(value, (int, float)):
            raise InclineError("Enter a number for this property.")
        limits = row["range"]
        if not limits["min"] <= value <= limits["max"]:
            raise InclineError(
                f"Keep {row['label'].lower()} from {limits['min']} to {limits['max']}."
            )
        if field in {"heightChange", "stepLength"}:
            tenths = int(Decimal(str(stepped_number(value, limits))) * 10)
            if field == "heightChange" and tenths == 0:
                raise InclineError("Height change per step cannot be zero.")
            values[
                "heightChangeTenths" if field == "heightChange" else "stepLengthTenths"
            ] = tenths
        elif value != int(value):
            raise InclineError("Enter a whole number.")
        else:
            values[str(field)] = int(value)
    elif field == "direction":
        if not isinstance(value, str) or value not in CARDINAL_VECTORS:
            raise InclineError("Choose a direction from the start.")
        values["direction"] = value
    elif field == "entryEnds":
        if not isinstance(value, str) or value not in {
            option["id"] for option in row["options"]
        }:
            raise InclineError("Choose which ends allow entry.")
        values["entryEnds"] = value
    else:
        values[str(field)] = value
    return candidate(values)


def authored_kind(
    service: InclineService, *, guard: Callable[[Incline, Incline | None], None]
) -> AuthoredKind[Incline]:
    """Bind incline projections and packets to the shared authoring flow.

    `guard` rejects geometry edits and deletion while someone is on the incline.
    """
    return AuthoredKind(
        noun="incline",
        error=InclineError,
        entities=lambda: service.inclines,
        add=service.add,
        update=service.update,
        remove=service.remove,
        candidate=candidate,
        new_draft=new_draft,
        project=project,
        set_field=set_field,
        upsert=lambda incline: InclineUpsertPacket(
            type="incline_upsert", incline=incline
        ),
        removed=lambda incline_id: InclineRemovePacket(
            type="incline_remove", inclineId=incline_id
        ),
        result=lambda entity_id, **values: InclineAuthoringResultPacket(
            type="incline_authoring_result", inclineId=entity_id, **values
        ),
        action_result=lambda entity_id, **values: InclineActionResultPacket(
            type="incline_action_result", inclineId=entity_id, **values
        ),
        guard=guard,
        creation_notice=lambda incline: (
            "Endpoint elevation is fractional. See World issues."
            if incline.endZ is None
            else "Landing platform missing. See World issues."
            if service.unsupported_endpoints(incline)
            else ""
        ),
    )
