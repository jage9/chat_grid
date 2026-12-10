"""Author and resolve fixed or firing-local references for item rule actions."""

from __future__ import annotations

from typing import TYPE_CHECKING, Any

if TYPE_CHECKING:
    from ..client import ClientConnection
    from .registry import RuleContext


def item_reference_fields(
    field: str, label: str, tooltip: str
) -> tuple[dict[str, Any], ...]:
    """Project one shared fixed or selected item selector and its fixed value."""
    mode = f"{field}_from"
    return (
        {
            "id": mode,
            "label": f"{label} from",
            "tooltip": "Choose a fixed item or use the item selected by Choose in this firing.",
            "valueType": "list",
            "options": ["fixed", "selected"],
            "default": "fixed",
        },
        {
            "id": field,
            "label": label,
            "tooltip": tooltip,
            "valueType": "text",
            "choicesFrom": "items",
            "maxLength": 64,
            "default": "",
            "visibleWhen": {mode: "fixed"},
        },
    )


def item_reference(ctx: RuleContext, args: dict[str, Any], field: str) -> str | None:
    """Resolve a selected item only while its original eligibility still holds."""
    if args.get(f"{field}_from", "fixed") != "selected":
        return str(args.get(field, ""))
    from .choices import resolve_selection

    item = resolve_selection(ctx, "item")
    return item.id if item is not None else None


def item_match(ctx: RuleContext, args: dict[str, Any]) -> dict[str, Any] | None:
    """Resolve a selected item to the existing exact-identity inventory match."""
    if args.get("match") != "selected":
        return args
    from .choices import resolve_selection

    item = resolve_selection(ctx, "item")
    return {"match": "item", "item": item.id} if item is not None else None


def recipient(ctx: RuleContext, mode: str) -> ClientConnection | None:
    """Resolve the triggering actor or an eligible user from this firing's choice."""
    if mode != "selected":
        return ctx.actor
    from .choices import resolve_selection

    return resolve_selection(ctx, "user")
