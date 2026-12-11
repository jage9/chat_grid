"""Project checkpoint controls and human-readable world comparisons for clients."""

from .protocol_models.builder import CheckpointPreview, CheckpointSummary
from .protocol_models.common import CHECKPOINT_LABEL_MAX_LENGTH
from .world_state import PAGE_SIZE
from .items.registry import item_datasets
from .protocol_models.context_actions import (
    ContextActionDescriptor,
    InteractionAction,
    InteractionActionExecutor,
)
from .wire_metadata import CheckpointMenuAction

DATASET_LABELS = {
    "structures": "walls",
    **{spec.name: spec.label for spec in item_datasets() if spec.label},
}


def _row(
    identifier: str,
    label: str,
    tooltip: str,
    *,
    action: str | None = None,
    data: dict[str, str] | None = None,
    presentation: str | None = None,
    capability: str | None = None,
) -> CheckpointMenuAction:
    row: dict = {"id": identifier, "label": label, "tooltip": tooltip}
    if action:
        row["executor"] = {
            "kind": "interaction",
            "action": {"id": action, "data": data or {}},
        }
    else:
        row["executor"] = {"kind": "client", "adapter": f"checkpoint.{identifier}"}
    if presentation:
        row["presentation"] = presentation
    if capability:
        row["capability"] = capability
    return row  # type: ignore[return-value]


def checkpoint_ui(
    permissions: set[str], page: int = 0, has_next: bool | None = None
) -> dict:
    """Return current choices and input constraints, including an explicit empty offer."""
    view = "world.checkpoint.view" in permissions
    restore = view and "world.checkpoint.restore" in permissions
    home = []
    if "world.checkpoint.capture" in permissions:
        home.append(
            _row(
                "save",
                "Save checkpoint",
                "Save the current world layout, items and recorded songs together.",
                action="capture",
                presentation="input",
                capability="capture",
            )
        )
    if view:
        home.append(
            _row(
                "browse",
                "Browse checkpoints",
                "Browse saved checkpoints and preview their changes before restoring.",
                action="list",
                data={"page": "0"},
                capability="view",
            )
        )
    preview = (
        [
            _row(
                "summary",
                "Preview changes",
                "Read the reviewed world changes.",
                presentation="readout",
                capability="view",
            )
        ]
        if view
        else []
    )
    if restore:
        preview.append(
            _row(
                "restore",
                "Restore this checkpoint",
                "Replace the authored world for everyone. A recovery checkpoint is saved before restore.",
                presentation="confirm",
                capability="restore",
            )
        )
    return {
        "pages": {
            "home": home,
            "list": [
                row
                for row in (
                    _row(
                        "previous",
                        "Previous page",
                        f"Show the previous {PAGE_SIZE} checkpoints.",
                        action="list",
                        data={"page": str(page - 1)},
                        capability="view",
                    )
                    if page > 0
                    else None,
                    _row(
                        "next",
                        "Next page",
                        f"Show the next {PAGE_SIZE} checkpoints.",
                        action="list",
                        data={"page": str(page + 1)},
                        capability="view",
                    )
                    if has_next is not False
                    else None,
                    _row(
                        "empty",
                        "No saved checkpoints.",
                        "Save a checkpoint to preserve the current world for a later restore.",
                        presentation="empty",
                        capability="view",
                    ),
                )
                if row is not None
            ]
            if view
            else [],
            "preview": preview,
            "confirm": [
                _row("no", "No", "Keep the current world."),
                _row(
                    "yes",
                    "Yes, restore for everyone",
                    "Restore the reviewed checkpoint.",
                ),
            ]
            if restore
            else [],
        },
        "titles": {
            "home": "World checkpoints",
            "list": "Checkpoints",
            "preview": "Checkpoint preview",
            "confirm": "Confirm world restore",
        },
        "labelField": {
            "id": "label",
            "label": "Checkpoint label",
            "tooltip": "Name this saved world so builders can recognize it before restoring.",
            "valueType": "text",
            "maxLength": CHECKPOINT_LABEL_MAX_LENGTH,
        },
    }


def project_summary(value: CheckpointSummary) -> CheckpointSummary:
    """Attach the server's dataset names and entry help, leaving time formatting local."""
    value.displayLabel = ", ".join(
        [
            value.label or "Unnamed checkpoint",
            *[f"{count} {_dataset(key)}" for key, count in value.counts.items()],
        ]
    )
    value.tooltip = f"Saved by {value.createdBy}. Preview the changes restoring this checkpoint would make."
    value.previewAction = ContextActionDescriptor(
        id="preview",
        label=value.displayLabel,
        tooltip=value.tooltip,
        executor=InteractionActionExecutor(
            action=InteractionAction(id="preview", data={"checkpointId": value.id})
        ),
    )
    return value


def _dataset(key: str) -> str:
    return DATASET_LABELS.get(key, key)


def project_preview(
    value: CheckpointPreview, can_restore: bool = True
) -> CheckpointPreview:
    """Attach canonical comparison text and the exact confirmation question."""
    project_summary(value.checkpoint)
    changes = [
        f"{_dataset(key)}: {change.added} added, {change.removed} removed, {change.modified} modified"
        for key, change in value.changes.items()
    ]
    value.summary = ". ".join(
        [value.checkpoint.displayLabel, *(changes or ["No changes"]), *value.warnings]
    )
    value.confirmationPrompt = f"Restore {value.checkpoint.label or 'this checkpoint'} for everyone? {value.summary}"
    value.restoreAction = (
        ContextActionDescriptor(
            id="restore",
            label="Restore this checkpoint",
            tooltip="Replace the authored world for everyone. A recovery checkpoint is saved before restore.",
            executor=InteractionActionExecutor(
                action=InteractionAction(
                    id="restore",
                    data={
                        "checkpointId": value.checkpoint.id,
                        "worldRevision": value.worldRevision,
                    },
                )
            ),
        )
        if can_restore
        else None
    )
    return value
