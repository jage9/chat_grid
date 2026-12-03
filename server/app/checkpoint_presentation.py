"""Project checkpoint choices, constraints, and world descriptions for both clients."""

from __future__ import annotations

from .models import CHECKPOINT_LABEL_MAX_LENGTH, CheckpointPreview, CheckpointSummary
from .world_state import PAGE_SIZE

_DATASET_LABELS = {"structures": "walls", "piano_songs": "recorded songs"}


def row(identifier: str, label: str, tooltip: str) -> dict[str, str]:
    """Return one ordered accessible menu choice."""
    return {"id": identifier, "label": label, "tooltip": tooltip}


def controls(permissions: set[str]) -> dict:
    """Describe checkpoint entry controls for the actor's current grants."""
    home = []
    if permits(permissions, "capture"):
        home.append(
            row(
                "save",
                "Save checkpoint",
                "Save the current world layout, items and recorded songs together.",
            )
        )
    if permits(permissions, "list"):
        home.append(
            row(
                "browse",
                "Browse checkpoints",
                "Browse saved checkpoints and preview their changes before restoring.",
            )
        )
    return {
        "title": "World checkpoints",
        "listTitle": "Checkpoints",
        "previewTitle": "Checkpoint preview",
        "confirmTitle": "Confirm world restore",
        "allowedActions": [
            action
            for action in ("capture", "list", "preview", "restore")
            if permits(permissions, action)
        ],
        "homeRows": home,
        "labelField": {
            "title": "Save checkpoint",
            "label": "Checkpoint label",
            "prompt": "Checkpoint label. Enter saves.",
            "maxLength": CHECKPOINT_LABEL_MAX_LENGTH,
        },
    }


def permits(permissions: set[str], action: str) -> bool:
    """Use the same current authority for projected controls and submitted intents."""
    permission = {
        "capture": "world.checkpoint.capture",
        "list": "world.checkpoint.view",
        "preview": "world.checkpoint.view",
        "restore": "world.checkpoint.restore",
    }[action]
    return permission in permissions and (
        action != "restore" or "world.checkpoint.view" in permissions
    )


def summary(value: dict) -> CheckpointSummary:
    """Describe immutable metadata without exposing checkpoint contents."""
    return CheckpointSummary.model_validate(
        {
            **value,
            "displayName": value["label"] or "Unnamed checkpoint",
            "countsText": ", ".join(
                f"{count} {_DATASET_LABELS.get(kind, kind)}"
                for kind, count in value["counts"].items()
            ),
            "tooltip": f"Saved by {value['createdBy']}. Press Enter to preview changes.",
        }
    )


def preview(value: dict, permissions: set[str]) -> CheckpointPreview:
    """Describe a revision-bound comparison and its currently permitted actions."""
    changes = (
        ". ".join(
            f"{_DATASET_LABELS.get(kind, kind)}: {change['added']} added, {change['removed']} removed, {change['modified']} modified"
            for kind, change in value["changes"].items()
        )
        or "No changes."
    )
    description = ". ".join([changes, *value["warnings"]])
    rows = [row("summary", "Preview changes", description)]
    confirmation_rows = []
    if permits(permissions, "restore"):
        rows.append(
            row(
                "restore",
                "Restore this checkpoint",
                "Replace the authored world for everyone. A recovery checkpoint is saved before restore.",
            )
        )
        confirmation_rows = [
            row("no", "No", "Keep the current world."),
            row("yes", "Yes", "Restore the reviewed checkpoint for everyone."),
        ]
    return CheckpointPreview.model_validate(
        {
            **value,
            "checkpoint": summary(value["checkpoint"]),
            "summary": description,
            "rows": rows,
            "confirmationPrompt": "Restore this checkpoint for everyone?",
            "confirmationRows": confirmation_rows,
        }
    )


def navigation(page: int, has_next: bool, empty: bool) -> list[dict[str, str]]:
    """Describe paging and empty-list feedback using the actual page size."""
    rows = []
    if page > 0:
        rows.append(
            row(
                "previous",
                "Previous page",
                f"Show the previous {PAGE_SIZE} checkpoints.",
            )
        )
    if has_next:
        rows.append(row("next", "Next page", f"Show the next {PAGE_SIZE} checkpoints."))
    if not rows and empty:
        rows.append(
            row(
                "empty", "No saved checkpoints.", "Escape returns to World checkpoints."
            )
        )
    return rows
