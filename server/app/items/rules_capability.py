"""Description, tags, rules and rule variables shared by every item type."""

from __future__ import annotations

import re

from .capabilities import ItemCapability
from ..item_rules.model import validate_rules, validate_variables
from ..protocol_models.items import WorldItem

MAX_DESCRIPTION_LENGTH = 1000
MAX_TAGS = 8
_TAG = re.compile(r"^[a-z0-9-]{1,32}$")
RULE_PARAMS = ("rules", "ruleVariables")


def _tags(value: object) -> str:
    if not isinstance(value, str):
        raise ValueError("Tags must be text.")
    tags = list(
        dict.fromkeys(tag.strip().lower() for tag in value.split(",") if tag.strip())
    )
    if len(tags) > MAX_TAGS or any(not _TAG.match(tag) for tag in tags):
        raise ValueError(
            f"Use up to {MAX_TAGS} tags of letters, digits and hyphens, separated by commas."
        )
    return ", ".join(tags)


def rules_capability() -> ItemCapability:
    """Own the fields every item uses for descriptions, tags and rules."""

    def validate(item: WorldItem, params: dict) -> dict:
        variables = params.get("ruleVariables", item.params.get("ruleVariables", []))
        description = params.get("description", item.params.get("description", ""))
        if (
            not isinstance(description, str)
            or len(description) > MAX_DESCRIPTION_LENGTH
        ):
            raise ValueError(
                f"Description must be text of {MAX_DESCRIPTION_LENGTH} characters or less."
            )
        return {
            "description": description,
            "tags": _tags(params.get("tags", item.params.get("tags", ""))),
            "rules": validate_rules(params.get("rules", item.params.get("rules", []))),
            "ruleVariables": validate_variables(
                variables,
                # An unrelated edit keeps a pair saved before names ignored capitals.
                legacy=variables == item.params.get("ruleVariables", []),
            ),
        }

    return ItemCapability(
        name="rules",
        defaults={"description": "", "tags": "", "rules": [], "ruleVariables": []},
        metadata={
            "description": {
                "valueType": "text",
                "label": "Description",
                "tooltip": "What players read when they inspect this item.",
                "maxLength": MAX_DESCRIPTION_LENGTH,
            },
            "tags": {
                "valueType": "text",
                "label": "Tags",
                "tooltip": "Short labels separated by commas, such as key-red or ticket. Rules can check for a held item with a tag.",
                "maxLength": MAX_TAGS * 34,
            },
            "rules": {
                "label": "Rules",
                "tooltip": "When-if-then rules that run on this item. Open Rules to change them.",
            },
            "ruleVariables": {
                "label": "Variables",
                "tooltip": "Typed values this item's rules can read and change.",
            },
        },
        editable=("description", "tags"),
        validate=validate,
    )
