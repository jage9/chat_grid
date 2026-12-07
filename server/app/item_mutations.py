"""Committed item revisions distinguish authored values from volatile runtime state."""

from __future__ import annotations

from copy import deepcopy
from dataclasses import dataclass

from .item_catalog import ITEM_TYPE_EDITABLE_PROPERTIES, get_item_global_properties
from .item_editor import editor_fields
from .protocol_models.items import WorldItem


@dataclass(frozen=True)
class AuthoredSnapshot:
    """Copy raw authored values before mutation, including nested effect chains.

    Values for hidden declared fields are retained too. Comparison uses the union
    of visible keys before/after and notices visibility changes themselves, while
    fields hidden in both states cannot invalidate an unrelated editor draft.
    """

    _values: dict[str, object]
    _visible: frozenset[str]

    @classmethod
    def capture(cls, item: WorldItem) -> AuthoredSnapshot:
        """Snapshot authoritative editor geometry and raw, unabridged param values."""
        available = {
            **get_item_global_properties(item.type),
            **item.params,
            "title": item.title,
        }
        values = {
            key: available.get(key, "")
            for key in ITEM_TYPE_EDITABLE_PROPERTIES.get(item.type, ())
        }
        rows = editor_fields(item)
        for row in rows:
            key = row["id"]
            # Editor rows summarize effects and other arrays. Keep their full
            # raw values, while using projected geometry for computed fields.
            raw = available.get(key)
            values[key] = raw if isinstance(raw, (list, dict)) else row["value"]
        return cls(deepcopy(values), frozenset(row["id"] for row in rows))

    def changed(self, item: WorldItem) -> bool:
        """Compare copied values against the current authored projection."""
        after = self.capture(item)
        keys = self._visible | after._visible
        return self._visible != after._visible or any(
            self._values.get(key) != after._values.get(key) for key in keys
        )


def _stamp(item: WorldItem, now_ms: int, actor: tuple[str, str]) -> None:
    item.updatedAt = now_ms
    item.updatedBy, item.updatedByName = actor


def commit_item_mutation(
    item: WorldItem,
    before: AuthoredSnapshot,
    *,
    now_ms: int,
    actor: tuple[str, str],
    force_revision: bool = False,
) -> None:
    """Stamp a validated commit and invalidate drafts when authored state changes.

    Explicit field/content/ownership commits pass force_revision=True. The caller
    captures before changing any live values, then retains persistence/delivery.
    """
    if force_revision or before.changed(item):
        item.version += 1
    _stamp(item, now_ms, actor)


def record_runtime_mutation(
    item: WorldItem, *, now_ms: int, actor: tuple[str, str]
) -> None:
    """Stamp known runtime-only progress without changing authoring revisions.

    Use only for fields owned as volatile runtime state, such as cabin motion.
    Authored controls and content must use a captured commit instead.
    """
    _stamp(item, now_ms, actor)
