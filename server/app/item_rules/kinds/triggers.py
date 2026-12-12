"""Triggers caused by a person using, carrying or walking over the item."""

from __future__ import annotations

from ..registry import RuleKind
from ..text_match import TEXT_COMPARISONS, case_field, text_matches

SIDES = ("any", "north", "south", "east", "west")
HEARD_PLACES = {"square": "on the square", "nearby": "nearby", "grid": "on the grid"}


def _side_field(field_id: str, label: str, tooltip: str) -> dict:
    return {
        "id": field_id,
        "label": label,
        "valueType": "list",
        "options": list(SIDES),
        "default": "any",
        "tooltip": tooltip,
    }


def _range_field() -> dict:
    return {
        "id": "squares",
        "label": "Squares",
        "tooltip": "How near counts, in squares from the item's nearest square, measured straight across.",
        "valueType": "number",
        "range": {"min": 1, "max": 30, "step": 1},
        "default": 3,
    }


def _side_matches(field_id: str):
    # A diagonal step counts for both of its sides.
    return lambda args, event: (
        args[field_id] == "any" or args[field_id] in event["sides"]
    )


def _side_text(args: dict, field_id: str, word: str) -> str:
    side = args.get(field_id, "any")
    return "" if side == "any" else f" {word} the {side}"


KINDS = (
    RuleKind(
        kind="used",
        role="trigger",
        label="Used",
        help="Runs when someone uses this item, after its own use. {result} is the item's outcome.",
        describe=lambda _args: "When used",
    ),
    RuleKind(
        kind="secondary_used",
        role="trigger",
        label="Secondary use",
        help="Runs when someone chooses this item's secondary use.",
        describe=lambda _args: "When secondary use is chosen",
    ),
    RuleKind(
        kind="stepped_on",
        role="trigger",
        label="Stepped on",
        help="Runs when someone walks onto this item from a square outside it.",
        describe=lambda args: "When stepped on" + _side_text(args, "from", "from"),
        fields=(
            _side_field(
                "from",
                "From",
                "The side the person walks in from. Any also counts steps from every side.",
            ),
        ),
        needs_actor=True,
        matches=_side_matches("from"),
    ),
    RuleKind(
        kind="stepped_off",
        role="trigger",
        label="Stepped off",
        help="Runs when someone walks off this item onto a square outside it.",
        describe=lambda args: "When stepped off" + _side_text(args, "toward", "toward"),
        fields=(
            _side_field(
                "toward",
                "Toward",
                "The side the person walks out toward. Any also counts steps toward every side.",
            ),
        ),
        needs_actor=True,
        matches=_side_matches("toward"),
    ),
    RuleKind(
        kind="came_in_range",
        role="trigger",
        label="Comes within range",
        help="Runs when someone moves from farther away to within a number of squares of this item, on its floor.",
        describe=lambda args: f"When someone comes within {args['squares']} squares",
        fields=(_range_field(),),
        needs_actor=True,
        matches=lambda args, event: event["after"] <= args["squares"] < event["before"],
    ),
    RuleKind(
        kind="left_range",
        role="trigger",
        label="Leaves range",
        help="Runs when someone moves from within a number of squares of this item to farther away.",
        describe=lambda args: f"When someone goes beyond {args['squares']} squares",
        fields=(_range_field(),),
        needs_actor=True,
        matches=lambda args, event: event["before"] <= args["squares"] < event["after"],
    ),
    RuleKind(
        kind="pa_picked_up",
        role="trigger",
        label="Picks someone up",
        help=(
            "Runs when this PA microphone starts picking someone up, as they come "
            "within its sensitivity distance or it is switched on near them. "
            "{actor} is the person and {result} is where the PA plays."
        ),
        describe=lambda _args: "When it picks someone up",
        needs_actor=True,
        item_types=("pa_microphone",),
    ),
    RuleKind(
        kind="pa_released",
        role="trigger",
        label="Stops picking someone up",
        help=(
            "Runs when this PA microphone stops picking someone up, as they move "
            "away, it is switched off or it can no longer play anywhere. {actor} "
            "is the person and {result} is where the PA played."
        ),
        describe=lambda _args: "When it stops picking someone up",
        needs_actor=True,
        item_types=("pa_microphone",),
    ),
    RuleKind(
        kind="picked_up",
        role="trigger",
        label="Picked up",
        help="Runs when someone picks this item up from the ground.",
        describe=lambda _args: "When picked up",
        needs_actor=True,
    ),
    RuleKind(
        kind="dropped",
        role="trigger",
        label="Dropped",
        help="Runs when someone drops this item. Items dropped because their carrier left do not count.",
        describe=lambda _args: "When dropped",
        needs_actor=True,
    ),
    RuleKind(
        kind="handed",
        role="trigger",
        label="Handed",
        help="Runs when someone hands this item to another person. {actor} gives it and {recipient} receives it.",
        describe=lambda _args: "When handed to someone",
        needs_actor=True,
    ),
    RuleKind(
        kind="named_action",
        role="trigger",
        label="Named action",
        help=(
            "Offers an action by this label, such as Pet or Knock, in the item's "
            "action menus to anyone who can use the item, and runs when they choose it."
        ),
        describe=lambda args: f"When {args['label'] or 'an unnamed action'} is chosen",
        fields=(
            {
                "id": "label",
                "label": "Label",
                "tooltip": "The name people choose in the item's actions, such as Pet or Knock.",
                "valueType": "text",
                "maxLength": 40,
                "default": "",
            },
            {
                "id": "tooltip",
                "label": "Tooltip",
                "tooltip": "Optional help read with the action in menus.",
                "valueType": "text",
                "maxLength": 200,
                "default": "",
            },
        ),
        needs_actor=True,
    ),
    RuleKind(
        kind="heard",
        role="trigger",
        label="Heard",
        help=(
            "Runs when someone says something in public chat where this item can hear "
            "it. {message} is what they said."
        ),
        describe=lambda args: (
            "When "
            + (
                "anything"
                if args["match"] == "any"
                else f"chat {args['match'].replace('_', ' ')} {args['text']}"
            )
            + f" is heard {HEARD_PLACES[args['where']]}"
        ),
        fields=(
            {
                "id": "where",
                "label": "Where",
                "tooltip": (
                    "On the square hears only people on the item's squares, or on its "
                    "carrier's square. Nearby uses the item's sound range. Grid hears "
                    "public chat from anywhere."
                ),
                "valueType": "list",
                "options": list(HEARD_PLACES),
                "default": "nearby",
            },
            {
                "id": "match",
                "label": "Match",
                "tooltip": "Any message, or messages that equal, contain, start with or end with the text.",
                "valueType": "list",
                "options": ["any", *TEXT_COMPARISONS],
                "default": "contains",
            },
            {
                "id": "text",
                "label": "Text",
                "tooltip": "The words to listen for.",
                "valueType": "text",
                "maxLength": 200,
                "default": "",
                "visibleWhen": {"match": list(TEXT_COMPARISONS)},
            },
            case_field("match"),
        ),
        needs_actor=True,
        matches=lambda args, event: (
            event["where"][args["where"]]
            and (
                args["match"] == "any"
                or bool(args["text"])
                and text_matches(
                    event["message"],
                    args["text"],
                    args["match"],
                    args["case_sensitive"],
                )
            )
        ),
    ),
)
