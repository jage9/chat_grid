"""Actions run in order once a rule's conditions hold."""

from __future__ import annotations

import random

from ..registry import Args, RuleContext, RuleKind

MAX_WAIT_SECONDS = 30


async def _say(ctx: RuleContext, args: Args) -> None:
    await ctx.engine.say(ctx, args["text"], args["to"])


async def _play_sound(ctx: RuleContext, args: Args) -> None:
    await ctx.engine.play_sound(ctx.item, args["sound"])


async def _set_variable(ctx: RuleContext, args: Args) -> None:
    ctx.engine.change_variable(ctx, args["name"], args["operation"], args["value"])


async def _switch(ctx: RuleContext, args: Args) -> None:
    await ctx.engine.switch_setting(ctx, args["setting"], args["state"])


async def _wait(ctx: RuleContext, args: Args) -> None:
    if ctx.pause is not None:
        await ctx.pause(float(args["seconds"]))


def _choices(text: str) -> list[str]:
    return [choice.strip() for choice in text.split(",") if choice.strip()]


async def _pick(ctx: RuleContext, args: Args) -> None:
    choices = _choices(ctx.engine.render(ctx, args["choices"]))
    ctx.values["result"] = random.choice(choices) if choices else ""  # nosec B311


async def _roll(ctx: RuleContext, args: Args) -> None:
    total = sum(
        random.randint(1, int(args["sides"]))  # nosec B311
        for _ in range(int(args["count"]))
    )
    ctx.values["result"] = str(total)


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
                "id": "to",
                "label": "To",
                "tooltip": "Actor sends only to the person who caused the rule. Nearby, region and everyone work like use text.",
                "valueType": "list",
                "options": ["actor", "nearby", "region", "everyone"],
                "default": "nearby",
            },
        ),
        describe=lambda args: f"say to {args['to']}: {args['text']}",
        run=_say,
    ),
    RuleKind(
        kind="play_sound",
        role="action",
        label="Play sound",
        help="Play a sound from the sound library at this item.",
        fields=(
            {
                "id": "sound",
                "label": "Sound",
                "tooltip": "The sound to play from this item.",
                "valueType": "sound",
                "soundPurpose": "one-shot",
                "maxLength": 2048,
                "default": "",
            },
        ),
        describe=lambda args: f"play {args['sound'] or 'no sound'}",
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
                "tooltip": "Set replaces the value. Add adds to a number.",
                "valueType": "list",
                "options": ["set", "add"],
                "default": "set",
            },
            {
                "id": "value",
                "variables": True,
                "label": "Value",
                "tooltip": "The new value, or the amount to add.",
                "valueType": "text",
                "maxLength": 80,
                "default": "",
            },
        ),
        describe=lambda args: (
            f"{args['operation']} {args['name']} {'to' if args['operation'] == 'set' else 'by'} {args['value']}"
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
        label="Pick random",
        help="Pick one choice at random. Later actions read it as {result}.",
        fields=(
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
        describe=lambda args: f"pick one of {args['choices'] or 'nothing'}",
        run=_pick,
    ),
    RuleKind(
        kind="roll",
        role="action",
        label="Roll dice",
        help="Roll dice and add them up. Later actions read the total as {result}.",
        fields=(
            {
                "id": "count",
                "label": "Dice",
                "tooltip": "How many dice to roll.",
                "valueType": "number",
                "range": {"min": 1, "max": 10, "step": 1},
                "default": 1,
            },
            {
                "id": "sides",
                "label": "Sides",
                "tooltip": "How many sides each die has.",
                "valueType": "number",
                "range": {"min": 2, "max": 100, "step": 1},
                "default": 6,
            },
        ),
        describe=lambda args: f"roll {args['count']}d{args['sides']}",
        run=_roll,
    ),
)
