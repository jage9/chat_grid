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
    """Compare a variable, or a written value such as {result}, with the rendered To.

    A variable compares by its own type and a missing one never matches. A
    written value compares as the chosen Number or Text, so text 001 and 1
    differ but numbers don't.
    """
    if args["operand"] == "variable":
        declaration = ctx.engine.declaration(ctx.item, args["name"])
        if declaration is None:
            return False
        kind = declaration["valueType"]
        current: object = ctx.engine.variables(ctx.item)[args["name"]]
    else:
        kind = args["compare_as"]
        current = ctx.engine.render(ctx, args["subject"])
    return compare_values(
        kind,
        current,
        ctx.engine.render(ctx, args["value"]),
        args["comparison"],
        args["case_sensitive"],
    )


def compare_values(
    kind: str, current: object, operand: str, comparison: str, case_sensitive: bool
) -> bool:
    """Compare `current` with written `operand` as a number, on/off or text."""
    if kind == "number":
        try:
            left, right = float(str(current).strip()), float(operand.strip())
        except ValueError:
            return False
        if not (math.isfinite(left) and math.isfinite(right)):
            return False
        if comparison == "equals":
            return left == right
        if comparison == "less":
            return left < right
        return comparison == "greater" and left > right
    if kind == "boolean":
        from ..model import _FALSE, _TRUE

        word = operand.strip().lower()
        if comparison != "equals" or word not in _TRUE | _FALSE:
            return False
        return current == (word in _TRUE)
    if comparison not in TEXT_COMPARISONS:
        return False  # Less and greater compare numbers only.
    return text_matches(str(current), operand, comparison, case_sensitive)


def _account(ctx: RuleContext) -> str | None:
    return (ctx.actor.user_id or ctx.actor.id) if ctx.actor is not None else None


def once_key(ctx: RuleContext) -> str:
    """Once per person memory: the rule's own, or one action's, as `rule#position`."""
    rule_id = str(ctx.rule["id"])
    return rule_id if ctx.step < 0 else f"{rule_id}#{ctx.step}"


def _once_check(ctx: RuleContext, args: Args) -> bool:
    account = _account(ctx)
    if account is None or ctx.actor is None:
        return False
    key = (ctx.item.id, once_key(ctx))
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
    key = once_key(ctx)
    if args["period"] == "visit":
        ctx.engine.visits(ctx.actor).add((ctx.item.id, key))
        return
    seen = ctx.engine.seen(ctx.item, key)
    seen.pop(account, None)
    seen[account] = ctx.engine.now_ms()
    while len(seen) > SEEN_LIMIT:
        seen.pop(next(iter(seen)))
    ctx.engine.state_changed()


def _is_owner(ctx: RuleContext, _args: Args) -> bool:
    return ctx.actor is not None and ctx.actor.user_id == ctx.item.createdBy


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
        label="Compare",
        help=(
            "Continue when a value compares as chosen: one of this item's variables, "
            "or a value such as {result} or {message} from earlier actions."
        ),
        fields=(
            {
                "id": "operand",
                "label": "Compare",
                "tooltip": (
                    "A variable compares by its own type. A value, such as {result}, "
                    "{message} or any text, compares as Compare as says."
                ),
                "valueType": "list",
                "options": ["variable", "value"],
                "default": "variable",
            },
            {
                "id": "name",
                "label": "Variable",
                "tooltip": "The item's variable to compare.",
                "valueType": "text",
                "maxLength": 32,
                "default": "",
                "visibleWhen": {"operand": ["variable"]},
            },
            {
                "id": "subject",
                "label": "Value",
                "tooltip": "What to compare, such as {result}. Placeholders are filled in first.",
                "variables": True,
                "valueType": "text",
                "maxLength": 80,
                "default": "",
                "visibleWhen": {"operand": ["value"]},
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
                "label": "To",
                "tooltip": "What to compare with, such as 5 or {var:best}. Placeholders are filled in first.",
                "variables": True,
                "valueType": "text",
                "maxLength": 80,
                "default": "",
            },
            {
                "id": "compare_as",
                "label": "Compare as",
                "tooltip": "Number compares 001 and 1 as equal; Text compares them as written.",
                "valueType": "list",
                "options": ["text", "number"],
                "default": "text",
                "visibleWhen": {"operand": ["value"]},
            },
            # Off keeps Equals as it always was: exact, with capitals.
            {**case_field("comparison"), "default": True},
        ),
        describe=lambda args: (
            f"{args['name'] if args['operand'] == 'variable' else args['subject']}"
            f" {args['comparison'].replace('_', ' ')} {args['value']}"
            + (
                " as a number"
                if args["operand"] == "value" and args["compare_as"] == "number"
                else ""
            )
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
)
