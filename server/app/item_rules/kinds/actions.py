"""Actions run in order once a rule's conditions hold."""

from __future__ import annotations

from ..registry import Args, RuleContext, RuleKind


async def _say(ctx: RuleContext, args: Args) -> None:
    await ctx.engine.say(ctx, args["text"], args["to"])


async def _play_sound(ctx: RuleContext, args: Args) -> None:
    await ctx.engine.play_sound(ctx.item, args["sound"])


async def _set_variable(ctx: RuleContext, args: Args) -> None:
    ctx.engine.change_variable(ctx, args["name"], args["operation"], args["value"])


KINDS = (
    RuleKind(
        kind="say",
        role="action",
        label="Say",
        help="Send a line of text. Use {actor}, {item}, {result}, {description} and {var:name}.",
        fields=(
            {
                "id": "text",
                "variables": True,
                "label": "Text",
                "tooltip": "The line to send. Use {actor}, {item}, {result}, {description} and {var:name}.",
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
                "tooltip": "The new value, or the amount to add. Use {result} to store the item's outcome.",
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
)
