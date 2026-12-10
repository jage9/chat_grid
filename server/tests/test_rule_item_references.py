"""Copied rule references follow active field metadata without rewriting other text."""

from copy import deepcopy
from dataclasses import replace

import pytest

from app.item_rules.model import validate_rules
from app.item_rules.registry import RULE_KINDS
from .test_item_rules import rule


@pytest.mark.parametrize("kind", ["holding", "consume_item", "exchange"])
@pytest.mark.parametrize("match", ["any", "tag", "item", "source"])
def test_remapping_respects_holding_match_mode_and_external_targets(world, kind, match):
    from app.item_rules.model import remap_item_references

    item = world.server.item_service.default_item(world.join("Builder"), "widget")
    part = {
        "kind": kind,
        "args": {
            "match": match,
            "item": "internal",
            "source": "internal",
            "value": "internal",
            **({"product": "external"} if kind == "exchange" else {}),
        },
    }
    item.params["rules"] = validate_rules(
        [
            rule(
                [] if kind == "holding" else [part],
                conditions=[part] if kind == "holding" else [],
            )
        ]
    )
    before = deepcopy(item.params["rules"])
    remap_item_references(item, {"internal": "copied"})
    args = item.params["rules"][0]["conditions" if kind == "holding" else "actions"][0][
        "args"
    ]
    expected = before[0]["conditions" if kind == "holding" else "actions"][0]["args"]
    if match in {"item", "source"}:
        expected[match] = "copied"
    assert args == expected


def test_remapping_visits_action_conditions_without_rewriting_labels_or_variables(
    world,
):
    from app.item_rules.model import remap_item_references

    original = world.server.item_service.default_item(world.join("Builder"), "widget")
    original.params.update(
        {
            "tags": "internal",
            "ruleVariables": [
                {"name": "internal", "valueType": "text", "initial": "internal"}
            ],
        }
    )
    original.params["rules"] = validate_rules(
        [
            rule(
                [
                    {
                        "kind": "create_item",
                        "args": {"source": "internal"},
                        "label": "internal",
                        "conditions": [
                            {
                                "kind": "holding",
                                "args": {"match": "item", "item": "internal"},
                            }
                        ],
                    },
                    {
                        "kind": "exchange",
                        "args": {
                            "match": "source",
                            "source": "external",
                            "product": "internal",
                        },
                    },
                    {"kind": "go_to", "args": {"target": "internal"}},
                    {"kind": "say", "args": {"text": "internal"}},
                    {
                        "kind": "set_variable",
                        "args": {"name": "internal", "value": "internal"},
                    },
                ]
            )
        ]
    )
    before = deepcopy(original)
    copied = original.model_copy(deep=True)
    remap_item_references(copied, {"internal": "copied"})
    actions = copied.params["rules"][0]["actions"]
    assert actions[0]["args"]["source"] == "copied"
    assert actions[0]["conditions"][0]["args"]["item"] == "copied"
    assert actions[1]["args"]["product"] == "copied"
    assert actions[1]["args"]["source"] == "external"
    assert actions[0]["label"] == "internal"
    assert actions[2:] == before.params["rules"][0]["actions"][2:]
    assert copied.params["tags"] == before.params["tags"]
    assert copied.params["ruleVariables"] == before.params["ruleVariables"]
    assert original == before


def test_reference_gating_uses_metadata_defaults_for_older_rules(world, monkeypatch):
    from app.item_rules.model import remap_item_references

    kind = RULE_KINDS["create_item"]
    fields = tuple(
        {**field, "visibleWhen": {"source_from": "fixed"}}
        if field["id"] == "source"
        else field
        for field in kind.fields
        if field["id"] not in {"source_from", "source_variable"}
    )
    monkeypatch.setitem(
        RULE_KINDS,
        "create_item",
        replace(
            kind,
            fields=(
                {
                    "id": "source_from",
                    "valueType": "list",
                    "options": ["fixed", "variable"],
                    "default": "fixed",
                },
                *fields,
                {"id": "source_variable", "valueType": "text", "default": ""},
            ),
        ),
    )
    item = world.server.item_service.default_item(world.join("Builder"), "widget")
    item.params["rules"] = [
        rule(
            [
                {"kind": "create_item", "args": {"source": "internal"}},
                {
                    "kind": "create_item",
                    "args": {
                        "source": "internal",
                        "source_from": "variable",
                        "source_variable": "internal",
                    },
                },
            ]
        )
    ]
    remap_item_references(item, {"internal": "copied"})
    first, second = item.params["rules"][0]["actions"]
    assert first["args"] == {"source": "copied"}
    assert second["args"] == {
        "source": "internal",
        "source_from": "variable",
        "source_variable": "internal",
    }
