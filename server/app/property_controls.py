"""Shared server resolution for metadata-driven property adjustments."""

from decimal import Decimal, ROUND_FLOOR
from typing import Any
import math
from .item_text import is_placeholder


def field_visible(values: dict, conditions: dict) -> bool:
    """Match a field's visibility conditions against the current property values."""
    for key, expected in conditions.items():
        actual = values.get(key)
        if isinstance(expected, str) and expected.startswith("!"):
            if (
                key == "emitSound"
                and expected == "!"
                and str(actual or "").strip().lower() in {"", "none", "off"}
            ):
                return False
            if str(actual) == expected[1:]:
                return False
        elif isinstance(expected, list):
            if actual not in expected:
                return False
        elif actual != expected:
            return False
    return True


def stepped_number(
    value: int | float, limits: dict, step_count: int = 0, *, clamp: bool = False
) -> int | float:
    """Snap to the declared anchor using decimal arithmetic, optionally clamping."""
    scale = Decimal(str(limits.get("step", 1)))
    anchor = Decimal(str(limits.get("anchor", limits.get("min", 0))))
    amount = Decimal(str(value))
    low = Decimal(str(limits.get("min", "-Infinity")))
    high = Decimal(str(limits.get("max", "Infinity")))
    if not amount.is_finite() or not low <= amount <= high:
        raise ValueError("Value is outside the field range.")
    steps = ((amount - anchor) / scale + Decimal("0.5")).to_integral_value(
        rounding=ROUND_FLOOR
    )
    result = anchor + scale * (steps + step_count)
    if clamp:
        result = min(high, max(low, result))
    elif not low <= result <= high:
        raise ValueError("End of range.")
    return int(result) if result == result.to_integral_value() else float(result)


def resolve_adjustment(
    current: object,
    metadata: dict[str, Any],
    operation: str,
    *,
    clamp: bool = False,
) -> str | bool | int | float:
    """Resolve a relative property operation; optionally clamp numeric page steps."""
    if operation not in {"previous", "next", "pageUp", "pageDown"}:
        raise ValueError("Invalid field adjustment.")
    options = metadata.get("options", [])
    page = operation in {"pageUp", "pageDown"}
    if options:
        values = [
            option.get("id", option) if isinstance(option, dict) else option
            for option in options
        ]
        index = values.index(current) if current in values else 0
        delta = max(1, min(10, len(values) - 1)) if page else 1
        if operation in {"previous", "pageUp"}:
            delta = -delta
        value = values[(index + delta) % len(values)]
        if isinstance(value, (str, bool, int, float)):
            return value
        raise ValueError("Invalid option value.")
    kind = metadata.get("valueType", "text")
    if kind == "boolean":
        return not current
    if kind not in {"number", "decimal"}:
        raise ValueError("This field has no stepped adjustment.")
    if isinstance(current, bool) or not isinstance(current, (int, float)):
        raise ValueError("Enter a number for this field.")
    direction = -1 if operation in {"previous", "pageDown"} else 1
    value = stepped_number(
        current,
        metadata.get("range", {}),
        direction * (10 if page else 1),
        clamp=clamp,
    )
    if clamp and value == current:
        raise ValueError("End of range.")
    return value


def display_value(value: str | bool | int | float, metadata: dict[str, Any]) -> str:
    """Format one canonical scalar using its shared option and boolean metadata."""
    options = metadata.get("options", [])
    for option in options:
        option_id = option.get("id", option) if isinstance(option, dict) else option
        if option_id == value and isinstance(option, dict):
            return str(option.get("label", value))
    if isinstance(value, bool):
        return "on" if value else "off"
    return str(value)


# Number fields that may hold a variable instead, or nothing when optional.
NUMERIC_TEMPLATE_TYPES = frozenset({"number", "decimal"})


def is_number_template(row: dict, value: object) -> bool:
    """Whether a number field that allows variables holds one placeholder such as {var:n}."""
    return (
        bool(row.get("variables")) and isinstance(value, str) and is_placeholder(value)
    )


def normalize_number(row: dict, value: object, *, clamp: bool = False) -> object:
    """Turn written numbers for a number field into numbers, keeping placeholders.

    `clamp` brings a written number into range and to the field's step, as runs
    always did for values saved before the field was numeric. An optional
    field keeps an empty value as unset.
    """
    kind = row.get("valueType")
    if kind not in NUMERIC_TEMPLATE_TYPES or not isinstance(value, str):
        return value
    if is_number_template(row, value):
        return value.strip()
    if row.get("optional") and not value.strip():
        return ""
    try:
        number = float(value.strip())
    except ValueError as exc:
        hint = " or a variable" if row.get("variables") else ""
        raise ValueError(f"{row.get('label', 'Value')} needs a number{hint}.") from exc
    if clamp and math.isfinite(number):
        bounds = row.get("range", {})
        if kind == "number" and bounds.get("step", 1) >= 1:
            number = float(int(number))
        number = max(
            bounds.get("min", -1_000_000), min(bounds.get("max", 1_000_000), number)
        )
    return int(number) if math.isfinite(number) and number.is_integer() else number


def validate_field_value(
    row: dict, value: object, *, error: type[ValueError] = ValueError
) -> None:
    """Validate scalar field metadata before domain-specific business rules."""
    kind = row.get("valueType")
    if kind in NUMERIC_TEMPLATE_TYPES and is_number_template(row, value):
        if len(str(value)) > row.get("maxLength", 1000):
            raise error("Enter text within the property length limit.")
        return
    if row.get("optional") and value == "":
        return  # Unset.
    if kind in {"number", "integer", "decimal", "coordinate"}:
        if (
            isinstance(value, bool)
            or not isinstance(value, (int, float))
            or not math.isfinite(value)
        ):
            raise error("Enter a finite number.")
        bounds = row.get("range", {})
        if not bounds.get("min", -1_000_000) <= value <= bounds.get("max", 1_000_000):
            raise error("Keep the value within the current property limits.")
        if (
            kind in {"integer", "coordinate"}
            or (kind != "decimal" and bounds.get("step", 1) >= 1)
        ) and value != int(value):
            raise error("Enter a whole number for this property.")
    elif kind == "boolean":
        if not isinstance(value, bool):
            raise error("Choose Yes or No for this property.")
    elif kind in {"text", "sound", "coordinates", "protected"}:
        if (
            not isinstance(value, str)
            or len(value) > row.get("maxLength", 1000)
            or len(value.strip()) < row.get("minLength", 0)
        ):
            raise error("Enter text within the property length limit.")
    elif kind in {"list", "enumeration"}:
        if not any(
            value == (option.get("id") if isinstance(option, dict) else option)
            for option in row.get("options", [])
        ):
            raise error("Choose one of this property's available options.")
    elif row["id"] not in {"pin", "clearPin"}:
        raise error("This row is an action, not an editable property.")
