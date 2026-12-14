"""Actions run in order once a rule's conditions hold."""

from __future__ import annotations

from ...items.channel_capability import BEHAVIOR_OPTIONS, PRIORITY_RANGE

import math
import random

from ...choice_list import split_choices
from ..holdings import MAX_BATCH, MAX_COUNT, describe_match, match_fields
from ..registry import MAX_LABEL, Args, RuleContext, RuleKind
from ..prompts import (
    MAX_ANSWER_LENGTH,
    MAX_CHOICES,
    NUMBER_LIMIT,
    MIN_STEP,
    number_answer,
    number_limits,
    text_answer,
)
from ..selection import choose
from ..choices import CHOICE_SOURCES, ITEM_SOURCES, NEARBY_SOURCES, candidates
from ..targets import item_reference_fields

MAX_WAIT_SECONDS = 30
MAX_DICE = 100
RANDOM_NUMBER_LIMIT = 1_000_000
MAX_CHOICES_TEXT = 4000
# Copies one Create item action may make at once.


async def _say(ctx: RuleContext, args: Args) -> str | None:
    return await ctx.engine.say(ctx, args["text"], args["who"], args["where"])


def _audience(args: Args) -> str:
    if args["who"] == "actor":
        return "actor"
    place = {"nearby": "nearby", "region": "in the region", "grid": "on the grid"}
    return f"{args['who']} {place[args['where']]}"


async def _teleport(ctx: RuleContext, args: Args) -> str | None:
    return await ctx.engine.teleport(ctx, args["destination"], args["style"])


async def _create_item(ctx: RuleContext, args: Args) -> str | None:
    return await ctx.engine.create_items(ctx, args)


def _describe_create(args: Args) -> str:
    source = (
        "the item selected by Choose"
        if args.get("source_from") == "selected"
        else "the chosen item"
    )
    person = (
        "the selected user" if args.get("recipient") == "selected" else "the person"
    )
    destination = {
        "inventory": f"for {person}",
        "actor_square": f"on {person}'s square",
        "item_square": "on this item's square",
    }[args["destination"]]
    return f"create {args['quantity']} of {source} {destination}"


async def _exchange(ctx: RuleContext, args: Args) -> str | None:
    return await ctx.engine.exchange_items(ctx, args)


async def _consume(ctx: RuleContext, args: Args) -> str | None:
    return await ctx.engine.consume_items(ctx, args, int(args["quantity"]))


async def _play_sound(ctx: RuleContext, args: Args) -> str | None:
    return await ctx.engine.play_sound(
        ctx,
        args["sound"],
        int(args["volume"]),
        mode=args.get("mode", "random"),
        selection_key=(str(ctx.rule["id"]), str(ctx.step)),
        channel=str(args.get("channel", "")),
        behavior=str(args.get("channelBehavior", "duck")),
        priority=int(args.get("channelPriority", 5)),
    )


async def _set_variable(ctx: RuleContext, args: Args) -> str | None:
    return await ctx.engine.change_variable(
        ctx, args["name"], args["operation"], args["value"]
    )


async def _switch(ctx: RuleContext, args: Args) -> str | None:
    return await ctx.engine.switch_setting(ctx, args["setting"], args["state"])


async def _wait(ctx: RuleContext, args: Args) -> None:
    if ctx.pause is not None:
        await ctx.pause(ctx.engine.sleep(float(args["seconds"])))
    return None


NOT_ANSWERED = "no answer came, so the rule stopped."


def _describe_choose(args: Args) -> str:
    prompt = args["prompt"] or "one"
    if args["choices_from"] == "text":
        return f"ask to choose {prompt}: {args['choices']}"
    source = next(
        option["label"].lower()
        for option in CHOICE_SOURCES
        if option["id"] == args["choices_from"]
    )
    return f"ask to choose {prompt} from {source}"


async def _choose(ctx: RuleContext, args: Args) -> str | None:
    ctx.selection = None
    dynamic = candidates(ctx, args) if args["choices_from"] != "text" else None
    choices = (
        _choices(ctx.engine.render(ctx, args["choices"], limit=MAX_CHOICES_TEXT))
        if dynamic is None
        else []
    )
    count = len(dynamic) if dynamic is not None else len(choices)
    if not count:
        if ctx.actor is not None:
            await ctx.engine.runtime.send_text_to(
                ctx.actor, "There are no eligible choices."
            )
        return "there are no eligible choices."
    prompt = ctx.engine.render(ctx, args["prompt"]) or "Choose one."
    if count > MAX_CHOICES:
        prompt += f" Showing the first {MAX_CHOICES} choices."
    answer = await ctx.engine.prompts.choose(
        ctx,
        prompt,
        choices[:MAX_CHOICES],
        ctx.engine.render(ctx, args["default"]).strip() if dynamic is None else "",
        dynamic=dynamic[:MAX_CHOICES] if dynamic is not None else None,
    )
    if answer is None:
        return NOT_ANSWERED
    ctx.values["result"] = answer
    ctx.answers += 1
    return None


def _bound(ctx: RuleContext, raw: object) -> float | None:
    text = ctx.engine.render(ctx, str(raw)).strip()
    return float(text) if text else None


async def _ask(ctx: RuleContext, args: Args) -> str | None:
    ctx.selection = None
    prompt = ctx.engine.render(ctx, args["prompt"]) or "Answer."
    if args["answer"] == "number":
        try:
            minimum, maximum, step = (
                _bound(ctx, args[key]) for key in ("minimum", "maximum", "step")
            )
        except ValueError:
            return "a limit is not a number."
        if problem := number_limits(minimum, maximum, step):
            return problem[0].lower() + problem[1:]
        accept = number_answer(minimum, maximum, step)
        length = 40
    else:
        low, length = args["min_length"], max(args["min_length"], args["max_length"])
        accept = text_answer(low, length)
    answer = await ctx.engine.prompts.ask(ctx, prompt, accept, length)
    if answer is None:
        return NOT_ANSWERED
    ctx.values["result"] = answer
    ctx.answers += 1
    return None


def _choices(text: str) -> list[str]:
    # A variable can produce invalid choices even when the authored list is valid.
    try:
        return split_choices(text)
    except ValueError:
        return []


async def _pick(ctx: RuleContext, args: Args) -> str | None:
    choices = _choices(ctx.engine.render(ctx, args["choices"], limit=MAX_CHOICES_TEXT))
    if not choices:
        ctx.values["result"] = ""
        return "there are no choices."
    if args["mode"] == "random":
        ctx.values["result"] = random.choice(choices)  # nosec B311
        return None
    # One place per item, rule and action; saving rules drops removed rules' places.
    picks = ctx.item.ruleState.setdefault("picks", {})
    state = picks.setdefault(str(ctx.rule["id"]), {}).setdefault(str(ctx.step), {})
    ctx.values["result"] = choices[choose(state, choices, args["mode"])]
    ctx.engine.state_changed()
    return None


def _whole(ctx: RuleContext, raw: object, low: int, high: int) -> int | None:
    """A rendered whole number clamped to its range, or None if it isn't a finite number."""
    try:
        number = float(ctx.engine.render(ctx, str(raw)).strip())
    except ValueError:
        return None
    if not math.isfinite(number):
        return None
    return max(low, min(high, int(number)))


async def _roll(ctx: RuleContext, args: Args) -> str | None:
    count = _whole(ctx, args["count"], 1, MAX_DICE)
    if count is None:
        return "the count is not a number."
    low = _whole(ctx, args["minimum"], -RANDOM_NUMBER_LIMIT, RANDOM_NUMBER_LIMIT)
    if low is None:
        return "the minimum is not a number."
    # `sides` is the stored name of the Maximum, kept from Roll dice.
    high = _whole(ctx, args["sides"], -RANDOM_NUMBER_LIMIT, RANDOM_NUMBER_LIMIT)
    if high is None:
        return "the maximum is not a number."
    if low > high:
        return f"the minimum {low} is above the maximum {high}."
    rolls = [random.randint(low, high) for _ in range(count)]  # nosec B311
    shown = ", ".join(str(value) for value in rolls)
    ctx.values["result"] = shown if count == 1 else f"{shown} (total {sum(rolls)})"
    return None


async def _end_rule(ctx: RuleContext, args: Args) -> str | None:
    return "the rule ended here."


async def _go_to(ctx: RuleContext, args: Args) -> str | None:
    ctx.jump = args["target"]
    return None


KINDS = (
    RuleKind(
        kind="say",
        role="action",
        label="Say",
        help="Send a line of text.",
        fields=(
            {
                "id": "text",
                "variables": True,
                "label": "Text",
                "tooltip": "The line to send.",
                "valueType": "text",
                "maxLength": 255,
                "default": "",
            },
            {
                "id": "who",
                "label": "Who",
                "tooltip": "Actor reads it alone: the person who caused the rule. Others reaches everyone in range except that person. Everyone includes them.",
                "valueType": "list",
                "options": ["actor", "others", "everyone"],
                "default": "everyone",
            },
            {
                "id": "where",
                "label": "Where",
                "tooltip": "Nearby reaches players within this item's sound range. Region reaches players in the same named region, or nearby players outside any region. Grid reaches the whole grid.",
                "valueType": "list",
                "options": ["nearby", "region", "grid"],
                "default": "nearby",
                "visibleWhen": {"who": "!actor"},
            },
        ),
        describe=lambda args: f"say to {_audience(args)}: {args['text']}",
        run=_say,
    ),
    RuleKind(
        kind="play_sound",
        role="action",
        label="Play sound",
        help="Play a sound from the sound library at this item, or on a channel.",
        fields=(
            {
                "id": "sound",
                "label": "Sound",
                "tooltip": "A sound library recording or playlist, {result}, or a declared {var:name}.",
                "valueType": "sound",
                "soundPurpose": "one-shot",
                "variables": True,
                "maxLength": 2048,
                "default": "",
            },
            {
                "id": "mode",
                "label": "Selection",
                "tooltip": "Random chooses any eligible recording. Sequential follows list order and wraps. Shuffle uses each recording once before another round.",
                "valueType": "list",
                "options": [
                    {
                        "id": "random",
                        "label": "Random",
                        "tooltip": "Choose an eligible recording at random.",
                    },
                    {
                        "id": "sequential",
                        "label": "Sequential",
                        "tooltip": "Follow playlist order and wrap to the first recording.",
                    },
                    {
                        "id": "shuffle",
                        "label": "Shuffle",
                        "tooltip": "Use each eligible recording once before starting another round.",
                    },
                ],
                "default": "random",
            },
            {
                "id": "volume",
                "label": "Volume",
                "tooltip": "How loud this action plays the sound, as a percent of its library volume.",
                "valueType": "number",
                "range": {"min": 0, "max": 100, "step": 5},
                "default": 100,
            },
            {
                "id": "channel",
                "label": "Channel",
                "tooltip": "Play the sound from a channel's receiving items and region instead of from this item. None plays it here.",
                "valueType": "text",
                "choicesFrom": "channels",
                "maxLength": 128,
                "default": "",
            },
            {
                "id": "channelBehavior",
                "label": "Channel behavior",
                "tooltip": "What the sound does to lower-priority audio on the channel while it plays.",
                "valueType": "list",
                "options": BEHAVIOR_OPTIONS,
                "visibleWhen": {"channel": "!"},
                "default": "duck",
            },
            {
                "id": "channelPriority",
                "label": "Channel priority",
                "tooltip": "Audio with a higher priority ducks or interrupts lower-priority audio on the same channel, as its behavior says.",
                "valueType": "number",
                "range": PRIORITY_RANGE,
                "visibleWhen": {"channel": "!"},
                "default": 5,
            },
        ),
        describe=lambda args: (
            f"play {args['sound'] or 'no sound'}"
            + (
                ""
                if args.get("volume", 100) == 100
                else f" at {args['volume']} percent"
            )
        ),
        run=_play_sound,
    ),
    RuleKind(
        kind="set_variable",
        role="action",
        label="Set variable",
        help="Set one of this item's variables, or add to a number.",
        fields=(
            {
                "id": "name",
                "label": "Variable",
                "tooltip": "The variable to change.",
                "valueType": "text",
                "maxLength": 32,
                "default": "",
            },
            {
                "id": "operation",
                "label": "Operation",
                "tooltip": (
                    "Set replaces the value. Add adds to a number. Next and Previous "
                    "move a list to its next or previous choice, wrapping at the ends."
                ),
                "valueType": "list",
                "options": ["set", "add", "next", "previous"],
                "default": "set",
            },
            {
                "id": "value",
                "variables": True,
                "label": "Value",
                "visibleWhen": {"operation": ["set", "add"]},
                "tooltip": "The new value, or the amount to add.",
                "valueType": "text",
                "maxLength": 80,
                "default": "",
            },
        ),
        describe=lambda args: (
            f"{args['operation']} {args['name']}"
            if args["operation"] in ("next", "previous")
            else f"{args['operation']} {args['name']} {'to' if args['operation'] == 'set' else 'by'} {args['value']}"
        ),
        run=_set_variable,
    ),
    RuleKind(
        kind="switch_setting",
        role="action",
        label="Switch setting",
        help="Turn one of this item's on/off settings on or off, or flip it.",
        fields=(
            {
                "id": "setting",
                "label": "Setting",
                "tooltip": "Which of this item's settings to change.",
                "valueType": "text",
                "choicesFrom": "switches",
                "maxLength": 64,
                "default": "",
            },
            {
                "id": "state",
                "label": "Turn",
                "tooltip": "Flip changes it to the opposite of what it is now.",
                "valueType": "list",
                "options": ["flip", "on", "off"],
                "default": "flip",
            },
        ),
        describe=lambda args: (
            f"flip {args['setting'] or 'no setting'}"
            if args["state"] == "flip"
            else f"turn {args['setting'] or 'no setting'} {args['state']}"
        ),
        run=_switch,
    ),
    RuleKind(
        kind="wait",
        role="action",
        label="Wait",
        help="Pause before the next action. The rule stops if the item or rule changes meanwhile.",
        fields=(
            {
                "id": "seconds",
                "label": "Seconds",
                "tooltip": "How long to pause.",
                "valueType": "number",
                "range": {"min": 0.1, "max": MAX_WAIT_SECONDS, "step": 0.1},
                "default": 1,
            },
        ),
        describe=lambda args: f"wait {args['seconds']} seconds",
        run=_wait,
    ),
    RuleKind(
        kind="pick_random",
        role="action",
        label="Pick",
        help=(
            "Pick one choice at random, in order, or shuffled so each comes up once "
            "a round. Later actions read it as {result}."
        ),
        fields=(
            {
                "id": "mode",
                "label": "Mode",
                "tooltip": (
                    "Random picks any choice each time. Sequential takes the next one, "
                    "starting over after the last. Shuffle takes each once in a random "
                    "order, then starts a new round."
                ),
                "valueType": "list",
                "options": ["random", "sequential", "shuffle"],
                "default": "random",
            },
            {
                "id": "choices",
                "variables": True,
                "label": "Choices",
                "tooltip": "Choices separated by commas. A variable holding such a list works too.",
                "valueType": "text",
                "maxLength": 255,
                "default": "",
            },
        ),
        describe=lambda args: (
            f"pick {'one' if args['mode'] == 'random' else 'the next'}"
            f" of {args['choices'] or 'nothing'}"
            + ("" if args["mode"] == "random" else f", {args['mode']}")
        ),
        run=_pick,
    ),
    RuleKind(
        kind="roll",
        role="action",
        label="Random number",
        help=(
            "Pick whole numbers between a minimum and maximum, both included. Later "
            "actions read them as {result}, with the total when there are several."
        ),
        fields=(
            {
                "id": "count",
                "variables": True,
                "label": "Count",
                "tooltip": "How many numbers to pick. A number variable works too, such as {var:number}.",
                "valueType": "number",
                "range": {"min": 1, "max": MAX_DICE, "step": 1},
                "maxLength": 40,
                "default": 1,
            },
            {
                "id": "minimum",
                "variables": True,
                "label": "Minimum",
                "tooltip": "The smallest number that can come up. A number variable works too.",
                "valueType": "number",
                "range": {
                    "min": -RANDOM_NUMBER_LIMIT,
                    "max": RANDOM_NUMBER_LIMIT,
                    "step": 1,
                },
                "maxLength": 40,
                "default": 1,
            },
            {
                "id": "sides",
                "variables": True,
                "label": "Maximum",
                "tooltip": "The largest number that can come up. For dice, the number of sides. A number variable works too.",
                "valueType": "number",
                "range": {
                    "min": -RANDOM_NUMBER_LIMIT,
                    "max": RANDOM_NUMBER_LIMIT,
                    "step": 1,
                },
                "maxLength": 40,
                "default": 100,
            },
        ),
        describe=lambda args: (
            f"pick {args['count']} from {args['minimum']} to {args['sides']}"
        ),
        run=_roll,
    ),
    RuleKind(
        kind="create_item",
        role="action",
        label="Create item",
        help=(
            "Give the person new copies of an item in the world, such as a ticket "
            "or a key. They own the copies. If none can be created, they are told "
            "why and the rule stops."
        ),
        needs_actor=True,
        stops_rule=True,
        fields=(
            *item_reference_fields(
                "source",
                "Source",
                "The item to copy, which you must own. Later changes affect only later copies.",
            ),
            {
                "id": "recipient",
                "label": "Recipient",
                "tooltip": "Give items to the person who triggered the rule or the user picked by Choose.",
                "valueType": "list",
                "options": ["actor", "selected"],
                "default": "actor",
            },
            {
                "id": "destination",
                "label": "Destination",
                "tooltip": (
                    "Inventory puts the copies in the recipient's hands and any that "
                    "don't fit at their feet. The other choices use the recipient's "
                    "square or this item's square."
                ),
                "valueType": "list",
                "options": ["inventory", "actor_square", "item_square"],
                "default": "inventory",
            },
            {
                "id": "quantity",
                "label": "Quantity",
                "tooltip": (
                    "How many to create each time. A stackable source gives one "
                    f"stack of any size; other items, up to {MAX_BATCH} copies."
                ),
                "valueType": "number",
                "range": {"min": 1, "max": MAX_COUNT, "step": 1},
                "default": 1,
            },
        ),
        describe=_describe_create,
        run=_create_item,
    ),
    RuleKind(
        kind="consume_item",
        role="action",
        label="Consume item",
        help=(
            "Take matching items the person holds, such as tickets, food or a key, "
            "counting each unit of a stack. Use Holding, Choose or Say "
            "first to check, price or confirm if you want. If they don't hold enough, nothing "
            "is taken, they are told why, and the rule stops."
        ),
        needs_actor=True,
        stops_rule=True,
        fields=(
            *match_fields("taken", selected=True),
            {
                "id": "quantity",
                "label": "Quantity",
                "tooltip": "How many units to take, counting each unit of a stack.",
                "valueType": "number",
                "range": {"min": 1, "max": MAX_COUNT, "step": 1},
                "default": 1,
            },
        ),
        describe=lambda args: f"consume {args['quantity']} of {describe_match(args)}",
        run=_consume,
    ),
    RuleKind(
        kind="exchange",
        role="action",
        label="Exchange",
        help=(
            "Take a price from what the person holds and give them copies of a "
            "product in one step, such as 15 tickets for a soda. They get the "
            "product only if they pay, and pay only if they can receive it. "
            "Otherwise nothing changes, they are told why, and the rule stops."
        ),
        needs_actor=True,
        stops_rule=True,
        fields=(
            *match_fields("paid", selected=True),
            {
                "id": "price",
                "label": "Price",
                "tooltip": "How many matching units to take, counting each unit of a stack.",
                "valueType": "number",
                "range": {"min": 1, "max": MAX_COUNT, "step": 1},
                "default": 1,
            },
            *item_reference_fields(
                "product", "Product", "The item to give copies of, which you must own."
            ),
            {
                "id": "quantity",
                "label": "Quantity",
                "tooltip": (
                    "How many of the product to give. A stackable product comes "
                    f"as one stack of any size; other items, up to {MAX_BATCH} copies."
                ),
                "valueType": "number",
                "range": {"min": 1, "max": MAX_COUNT, "step": 1},
                "default": 1,
            },
            {
                "id": "destination",
                "label": "Destination",
                "tooltip": (
                    "Inventory puts the product in the person's hands, and any that "
                    "doesn't fit at their feet. The other choices set it down on "
                    "the person's square or this item's square."
                ),
                "valueType": "list",
                "options": ["inventory", "actor_square", "item_square"],
                "default": "inventory",
            },
        ),
        describe=lambda args: (
            f"exchange {args['price']} of {describe_match(args)} "
            f"for {args['quantity']} of "
            + (
                "the item selected by Choose"
                if args.get("product_from") == "selected"
                else "the chosen product"
            )
        ),
        run=_exchange,
    ),
    RuleKind(
        kind="teleport",
        role="action",
        label="Teleport",
        help=(
            "Send the person to a square. If they cannot land there, they are "
            "told why and the rule stops."
        ),
        needs_actor=True,
        stops_rule=True,
        fields=(
            {
                "id": "destination",
                "variables": True,
                "label": "Destination",
                "tooltip": (
                    "Where to send the person, as x, y, z, such as 5, 10, 0. "
                    "Later actions read it as {result}."
                ),
                "valueType": "text",
                "maxLength": 100,
                "default": "0, 0, 0",
            },
            {
                "id": "style",
                "label": "Style",
                "tooltip": (
                    "Fade dims the sound out and back in over two seconds. Travel "
                    "moves the sound past the person along the way, as teleporting "
                    "from a list does."
                ),
                "valueType": "list",
                "options": ["fade", "travel"],
                "default": "travel",
            },
        ),
        describe=lambda args: f"teleport to {args['destination']}",
        run=_teleport,
    ),
    RuleKind(
        kind="choose",
        role="action",
        label="Choose",
        help=(
            "Ask the person who caused the rule to choose one answer from a list, "
            "such as yes, no. Later actions read it as {result}. If they close the "
            "question, walk away or don't answer, the rule stops."
        ),
        needs_actor=True,
        stops_rule=True,
        fields=(
            {
                "id": "prompt",
                "variables": True,
                "label": "Question",
                "tooltip": "What the person is asked. Placeholders are filled in.",
                "valueType": "text",
                "maxLength": 200,
                "default": "",
            },
            {
                "id": "choices_from",
                "label": "Choices from",
                "tooltip": "Offer written answers, live items or connected people. At most 100 choices are shown in their current order.",
                "valueType": "list",
                "options": CHOICE_SOURCES,
                "default": "text",
            },
            {
                "id": "choices",
                "variables": True,
                "label": "Choices",
                "tooltip": "Answers separated by commas, up to {MAX_CHOICES}. Quote an answer that has a comma.",
                "valueType": "text",
                "maxLength": 255,
                "default": "yes, no",
                "visibleWhen": {"choices_from": "text"},
            },
            *(
                {
                    **field,
                    "default": "any" if field["id"] == "match" else field["default"],
                    "visibleWhen": {
                        "choices_from": list(ITEM_SOURCES),
                        **field.get("visibleWhen", {}),
                    },
                }
                for field in match_fields("offered")
            ),
            {
                "id": "squares",
                "label": "Range",
                "tooltip": "Maximum straight-line distance from the person choosing, in squares. Another floor counts, and items use their nearest occupied square.",
                "valueType": "number",
                "range": {"min": 1, "max": 30, "step": 1},
                "default": 3,
                "visibleWhen": {"choices_from": list(NEARBY_SOURCES)},
            },
            {
                "id": "default",
                "variables": True,
                "label": "Starts on",
                "tooltip": "The answer the list starts on. Leave empty to start on the first.",
                "valueType": "text",
                "maxLength": 80,
                "default": "",
                "visibleWhen": {"choices_from": "text"},
            },
        ),
        describe=_describe_choose,
        run=_choose,
    ),
    RuleKind(
        kind="ask",
        role="action",
        label="Ask",
        help=(
            "Ask the person who caused the rule to type an answer, text or a number. "
            "Later actions read it as {result}. If they close the question, walk "
            "away or don't answer, the rule stops."
        ),
        needs_actor=True,
        stops_rule=True,
        fields=(
            {
                "id": "prompt",
                "variables": True,
                "label": "Question",
                "tooltip": "What the person is asked. Placeholders are filled in.",
                "valueType": "text",
                "maxLength": 200,
                "default": "",
            },
            {
                "id": "answer",
                "label": "Answer",
                "tooltip": "Text takes any words. Number takes a number, with optional limits.",
                "valueType": "list",
                "options": ["text", "number"],
                "default": "text",
            },
            {
                "id": "min_length",
                "label": "Shortest",
                "tooltip": "The fewest characters an answer can have.",
                "valueType": "number",
                "range": {"min": 0, "max": MAX_ANSWER_LENGTH, "step": 1},
                "default": 0,
                "visibleWhen": {"answer": ["text"]},
            },
            {
                "id": "max_length",
                "label": "Longest",
                "tooltip": "The most characters an answer can have.",
                "valueType": "number",
                "range": {"min": 1, "max": MAX_ANSWER_LENGTH, "step": 1},
                "default": MAX_ANSWER_LENGTH,
                "visibleWhen": {"answer": ["text"]},
            },
            {
                "id": "minimum",
                "variables": True,
                "optional": True,
                "label": "Minimum",
                "tooltip": "The smallest number accepted, such as -10 or 0.5, or a variable. Leave empty for no limit.",
                "valueType": "decimal",
                "range": {"min": -NUMBER_LIMIT, "max": NUMBER_LIMIT, "step": 1},
                "maxLength": 40,
                "default": "",
                "visibleWhen": {"answer": ["number"]},
            },
            {
                "id": "maximum",
                "variables": True,
                "optional": True,
                "label": "Maximum",
                "tooltip": "The largest number accepted, or a variable. Leave empty for no limit.",
                "valueType": "decimal",
                "range": {"min": -NUMBER_LIMIT, "max": NUMBER_LIMIT, "step": 1},
                "maxLength": 40,
                "default": "",
                "visibleWhen": {"answer": ["number"]},
            },
            {
                "id": "step",
                "variables": True,
                "optional": True,
                "label": "Step",
                "tooltip": "Accept only multiples of this from the minimum, or from 0, such as 1 for whole numbers. Leave empty for any number.",
                "valueType": "decimal",
                "range": {"min": MIN_STEP, "max": NUMBER_LIMIT, "step": 1},
                "maxLength": 40,
                "default": "",
                "visibleWhen": {"answer": ["number"]},
            },
        ),
        describe=lambda args: (
            f"ask {args['prompt'] or 'for an answer'}"
            + (", a number" if args["answer"] == "number" else "")
        ),
        run=_ask,
    ),
    RuleKind(
        kind="end_rule",
        role="action",
        label="End rule",
        help=(
            "Skip the rest of this rule's actions. What already ran stays done. "
            "Give it conditions to end early only sometimes."
        ),
        describe=lambda args: "end the rule",
        run=_end_rule,
        stops_rule=True,
    ),
    RuleKind(
        kind="go_to",
        role="action",
        label="Go to",
        help=(
            "Run the action with the chosen label next, earlier or later in this rule. "
            "Give it conditions to branch or to repeat until something changes."
        ),
        fields=(
            {
                "id": "target",
                "label": "Go to",
                "tooltip": "The labelled action to run next. Give an action a Label to list it here.",
                "valueType": "text",
                "choicesFrom": "labels",
                "maxLength": MAX_LABEL,
                "default": "",
            },
        ),
        describe=lambda args: f"go to {args['target'] or 'no label'}",
        run=_go_to,
    ),
)
