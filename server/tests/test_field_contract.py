"""Scalar metadata validation shared by authoring domains."""

import pytest

from app.property_controls import validate_field_value


def test_string_and_labeled_options_share_validation():
    for options in (["wood", "stone"], [{"id": "wood", "label": "Wood"}]):
        row = {"id": "surface", "valueType": "list", "options": options}
        validate_field_value(row, "wood")
        with pytest.raises(ValueError, match="available options"):
            validate_field_value(row, "unavailable")


@pytest.mark.parametrize("value", [True, float("inf"), float("nan"), "2", 2.5, 11])
def test_coordinates_require_finite_integers_inside_current_geometry(value):
    with pytest.raises(ValueError):
        validate_field_value(
            {"id": "x", "valueType": "coordinate", "range": {"min": -5, "max": 10}},
            value,
        )


def test_readonly_and_action_rows_cannot_accept_scalar_writes():
    for kind in ("action", "readonly"):
        with pytest.raises(ValueError, match="not an editable property"):
            validate_field_value({"id": "effects", "valueType": kind}, "anything")
