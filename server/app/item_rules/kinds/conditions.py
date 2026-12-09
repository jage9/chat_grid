"""Conditions checked in order before a rule's actions run."""

from __future__ import annotations

import math
import random

from ..text_match import TEXT_COMPARISONS, case_field, text_matches
from ..registry import Args, RuleContext, RuleKind

SEEN_LIMIT = 500


def _chance(_ctx: RuleContext, args: Args) -> bool:
    return random.randint(1, 100) <= args["percent"]  # nosec B311


def _setting(ctx: RuleContext, args: Args) -> bool:
    state = ctx.engine.setting_is_on(ctx.item, args["setting"])
    return state is not None and state == (args["state"] == "on")


def _holding(ctx: RuleContext, args: Args) -> bool:
    actor = ctx.actor
    if actor is None:
        return False
    held = [item for item in ctx.engine.items() if item.carrierId == actor.id]
    if args["match"] == "any":
        return bool(held)
    wanted = args["value"].strip().lower()
    if args["match"] == "item":
        return any(item.id == args["item"] for item in held)
    return any(
        wanted in {tag.strip() for tag in str(item.params.get("tags", "")).split(",")}
        for item in held
    )


def _variable(ctx: RuleContext, args: Args) -> bool:
    """Compare a variable with the rendered Value: numbers and on/off by type, else text.

    A Value that doesn't fit the variable's type, such as words compared with a
    number, is no match.
    """
    declaration = ctx.engine.declaration(ctx.item, args["name"])
    if declaration is None:
        return False
    current = ctx.engine.variables(ctx.item)[args["name"]]
    operand = ctx.engine.render(ctx, args["value"])
    comparison = args["comparison"]
    if declaration["valueType"] == "number":
        try:
            expected = float(operand.strip())
        except ValueError:
            return False
        if not math.isfinite(expected) or not isinstance(current, (int, float)):
            return False
        if comparison == "equals":
            return current == expected
        if comparison == "less":
            return current < expected
        return comparison == "greater" and current > expected
    if declaration["valueType"] == "boolean":
        from ..model import _FALSE, _TRUE

        word = operand.strip().lower()
        if comparison != "equals" or word not in _TRUE | _FALSE:
            return False
        return current == (word in _TRUE)
    if comparison not in TEXT_COMPARISONS:
        return False  # Less and greater compare numbers only.
    return text_matches(str(current), operand, comparison, args["case_sensitive"])


def _account(ctx: RuleContext) -> str | None:
    return (ctx.actor.user_id or ctx.actor.id) if ctx.actor is not None else None


def _once_check(ctx: RuleContext, args: Args) -> bool:
    account = _account(ctx)
    if account is None or ctx.actor is None:
        return False
    key = (ctx.item.id, str(ctx.rule["id"]))
    if args["period"] == "visit":
        return key not in ctx.engine.visits(ctx.actor)
    last = ctx.engine.seen(ctx.item, key[1]).get(account)
    if last is None:
        return True
    if args["period"] == "ever":
        return False
    return ctx.engine.now_ms() - last >= args["minutes"] * 60_000


def _once_commit(ctx: RuleContext, args: Args) -> None:
    account = _account(ctx)
    if account is None or ctx.actor is None:
        return
    rule_id = str(ctx.rule["id"])
    if args["period"] == "visit":
        ctx.engine.visits(ctx.actor).add((ctx.item.id, rule_id))
        return
    seen = ctx.engine.seen(ctx.item, rule_id)
    seen.pop(account, None)
    seen[account] = ctx.engine.now_ms()
    while len(seen) > SEEN_LIMIT:
        seen.pop(next(iter(seen)))
    ctx.engine.state_changed()


def _is_owner(ctx: RuleContext, _args: Args) -> bool:
    return ctx.actor is not None and ctx.actor.user_id == ctx.item.createdBy


def _compare(ctx: RuleContext, args: Args) -> bool:
    """Compare two rendered values: as numbers when both are numbers, else as text."""
    value = ctx.engine.render(ctx, args["value"])
    other = ctx.engine.render(ctx, args["to"])
    comparison = args["comparison"]
    try:
        left, right = float(value.strip()), float(other.strip())
    except ValueError:
        left = right = math.nan
    if math.isfinite(left) and math.isfinite(right):
        if comparison == "less":
            return left < right
        if comparison == "greater":
            return left > right
        if comparison == "equals":
            return left == right
    if comparison not in TEXT_COMPARISONS:
        return False  # Less and greater compare numbers only.
    return text_matches(value, other, comparison, args["case_sensitive"])


KINDS = (
    RuleKind(
        kind="chance",
        role="condition",
        label="Chance",
        help="Continue only some of the time.",
        fields=(
            {
                "id": "percent",
                "label": "Percent",
                "tooltip": "How often the rule continues, from 1 to 100 percent.",
                "valueType": "number",
                "range": {"min": 1, "max": 100, "step": 1},
                "default": 50,
            },
        ),
        describe=lambda args: f"{args['percent']}% chance",
        check=_chance,
    ),
    RuleKind(
        kind="holding",
        role="condition",
        label="Holding",
        help="Continue when the person is holding a matching item.",
        needs_actor=True,
        fields=(
            {
                "id": "match",
                "label": "Match",
                "tooltip": "Any item, an item with a tag, or one specific item.",
                "valueType": "list",
                "options": ["any", "tag", "item"],
                "default": "tag",
            },
            {
                "id": "value",
                "label": "Tag",
                "tooltip": "The tag the held item must have.",
                "valueType": "text",
                "maxLength": 128,
                "default": "",
                "visibleWhen": {"match": "tag"},
            },
            {
                "id": "item",
                "label": "Item",
                "tooltip": "The item that must be held. Choose from what you hold and the item list.",
                "valueType": "text",
                "choicesFrom": "items",
                "maxLength": 64,
                "default": "",
                "visibleWhen": {"match": "item"},
            },
        ),
        describe=lambda args: {
            "any": "holding any item",
            "tag": f"holding tag {args['value']}",
        }.get(args["match"], "holding the chosen item"),
        check=_holding,
    ),
    RuleKind(
        kind="variable",
        role="condition",
        label="Variable",
        help="Continue when one of this item's variables compares as chosen.",
        fields=(
            {
                "id": "name",
                "label": "Variable",
                "tooltip": "The variable to compare.",
                "valueType": "text",
                "maxLength": 32,
                "default": "",
            },
            {
                "id": "comparison",
                "label": "Comparison",
                "tooltip": (
                    "Equals works for every type. Less and greater compare numbers. "
                    "Contains, starts with and ends with compare text."
                ),
                "valueType": "list",
                "options": ["equals", "less", "greater", *TEXT_COMPARISONS[1:]],
                "default": "equals",
            },
            {
                "id": "value",
                "label": "Value",
                "tooltip": "The value to compare against, such as 5 or {var:best}. Placeholders are filled in first.",
                "variables": True,
                "valueType": "text",
                "maxLength": 80,
                "default": "",
            },
            # Off keeps Equals as it always was: exact, with capitals.
            {**case_field("comparison"), "default": True},
        ),
        describe=lambda args: (
            f"{args['name']} {args['comparison'].replace('_', ' ')} {args['value']}"
        ),
        check=_variable,
    ),
    RuleKind(
        kind="once_per_actor",
        role="condition",
        label="Once per person",
        help="Continue only if this person hasn't triggered the rule recently. A turn is used only when the actions run.",
        needs_actor=True,
        fields=(
            {
                "id": "period",
                "label": "Period",
                "tooltip": "Visit resets when the person logs out. Minutes waits a set time. Ever never repeats.",
                "valueType": "list",
                "options": ["visit", "minutes", "ever"],
                "default": "visit",
            },
            {
                "id": "minutes",
                "label": "Minutes",
                "tooltip": "How long before the same person can trigger the rule again.",
                "valueType": "number",
                "range": {"min": 1, "max": 10080, "step": 1},
                "default": 60,
                "visibleWhen": {"period": "minutes"},
            },
        ),
        describe=lambda args: (
            f"once every {args['minutes']} minutes per person"
            if args["period"] == "minutes"
            else f"once per {'visit' if args['period'] == 'visit' else 'person'}"
        ),
        check=_once_check,
        commit=_once_commit,
    ),
    RuleKind(
        kind="is_owner",
        role="condition",
        label="Is owner",
        help="Continue when the person owns this item.",
        needs_actor=True,
        describe=lambda _args: "the person owns this item",
        check=_is_owner,
    ),
    RuleKind(
        kind="setting",
        role="condition",
        label="Setting",
        help="Continue when one of this item's on/off settings is on, or off.",
        fields=(
            {
                "id": "setting",
                "label": "Setting",
                "tooltip": "Which of this item's settings to check.",
                "valueType": "text",
                "choicesFrom": "switches",
                "maxLength": 64,
                "default": "",
            },
            {
                "id": "state",
                "label": "Is",
                "tooltip": "Continue when the setting is in this state.",
                "valueType": "list",
                "options": ["on", "off"],
                "default": "on",
            },
        ),
        describe=lambda args: f"{args['setting'] or 'no setting'} is {args['state']}",
        check=_setting,
    ),
    RuleKind(
        kind="compare",
        role="condition",
        label="Compare",
        help=(
            "Continue when two values compare as chosen, such as {result} greater "
            "than 5. Checked when reached, so it can read what earlier actions did."
        ),
        fields=(
            {
                "id": "value",
                "variables": True,
                "label": "Value",
                "tooltip": "The first value, such as {result} or {var:score}.",
                "valueType": "text",
                "maxLength": 80,
                "default": "{result}",
            },
            {
                "id": "comparison",
                "label": "Comparison",
                "tooltip": (
                    "Two numbers compare as numbers. Less and greater need numbers. "
                    "Contains, starts with and ends with compare text."
                ),
                "valueType": "list",
                "options": ["equals", "less", "greater", *TEXT_COMPARISONS[1:]],
                "default": "equals",
            },
            {
                "id": "to",
                "variables": True,
                "label": "To",
                "tooltip": "The second value, such as 5, yes or {var:best}.",
                "valueType": "text",
                "maxLength": 80,
                "default": "",
            },
            case_field("comparison"),
        ),
        describe=lambda args: (
            f"{args['value']} {args['comparison'].replace('_', ' ')} {args['to']}"
        ),
        check=_compare,
    ),
)
