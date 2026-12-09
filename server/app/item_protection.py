"""Restrictions on issued items such as keys and tickets, and who may change them.

An item's owner is its `createdBy`. Protection is held separately: the
authority who set it (an issuer) and administrators, meaning anyone with
`item.edit.any`, may change it and are never restricted by it. Everyone else,
owner included, is refused the locked operations. Delete is never locked: an
owner may always dispose of their own copy.
"""

from __future__ import annotations

from typing import Literal

from .protocol_models.items import ItemProtection, WorldItem

Lock = Literal["edit", "duplicate", "handDrop", "transfer"]

# Editor row id, the lock it sets, its label and what turning it on does.
FIELDS: tuple[tuple[str, Lock, str, str], ...] = (
    (
        "lockEdit",
        "edit",
        "Lock editing",
        "Only the issuer and administrators may change this item's properties, rules or tags.",
    ),
    (
        "lockDuplicate",
        "duplicate",
        "Lock duplicating",
        "Only the issuer and administrators may duplicate this item.",
    ),
    (
        "lockHandDrop",
        "handDrop",
        "Lock handing and dropping",
        "Whoever holds this item keeps it: only the issuer and administrators may hand or drop it.",
    ),
    (
        "lockTransfer",
        "transfer",
        "Lock ownership transfer",
        "Only the issuer and administrators may transfer this item's ownership.",
    ),
)
LOCK_BY_FIELD: dict[str, Lock] = {field: lock for field, lock, _, _ in FIELDS}
REFUSALS: dict[Lock, str] = {
    "edit": "This item is protected from editing.",
    "duplicate": "This item is protected from duplication.",
    "handDrop": "This item is protected from being handed or dropped.",
    "transfer": "This item is protected from ownership transfer.",
}


def manages(item: WorldItem, user_id: str | None, administrator: bool) -> bool:
    """Whether this account may change the item's protection and ignore its locks.

    With no protection yet, the owner manages it; setting a lock makes them
    the authority.
    """
    if administrator:
        return True
    if not user_id:
        return False
    protection = item.protection
    if protection is None:
        return item.createdBy == user_id
    return protection.authorityId == user_id


def locked(
    item: WorldItem, lock: Lock, user_id: str | None, administrator: bool
) -> bool:
    """Whether this account is refused a locked operation on the item."""
    protection = item.protection
    return (
        protection is not None
        and getattr(protection, lock)
        and not manages(item, user_id, administrator)
    )


def editor_rows(item: WorldItem) -> list[dict]:
    """The lock settings as on/off rows; only carryable items are issued."""
    if "carryable" not in item.capabilities:
        return []
    protection = item.protection or ItemProtection(authorityId="", authorityName="")
    return [
        {
            "id": field,
            "value": getattr(protection, lock),
            "metadata": {"valueType": "boolean", "label": label, "tooltip": tooltip},
        }
        for field, lock, label, tooltip in FIELDS
    ]


def set_lock(item: WorldItem, field: str, on: bool, actor: tuple[str, str]) -> None:
    """Turn one lock on or off; the actor becomes the authority, if none is held."""
    if not isinstance(on, bool):
        raise ValueError("Choose on or off.")
    protection = item.protection or ItemProtection(
        authorityId=actor[0], authorityName=actor[1]
    )
    item.protection = protection.model_copy(update={LOCK_BY_FIELD[field]: on})


def describe(item: WorldItem) -> str:
    """Inspect's readout: the locks in force and who manages them."""
    protection = item.protection
    if protection is None:
        return "none"
    names = [
        label.removeprefix("Lock ")
        for _, lock, label, _ in FIELDS
        if getattr(protection, lock)
    ]
    held = ", ".join(names) if names else "nothing"
    return (
        f"locks {held}; managed by {protection.authorityName or protection.authorityId}"
    )
