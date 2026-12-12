"""Resolve Play sound values against the current public sound library."""

from __future__ import annotations

from itertools import chain
from typing import TYPE_CHECKING

from ..sound_sources import SoundSourceError

if TYPE_CHECKING:
    from ..sound_library import SoundLibrary


def resolve_one_shot_sound_reference(library: SoundLibrary, value: str) -> str:
    """Return a validated stable ref for an ID or unique display name.

    Display names are matched case-insensitively against the full catalog so a
    duplicate name stays ambiguous even when only one resource is currently
    playable. One-shot eligibility is then checked through the library's own
    validation path.
    """
    name_or_reference = value.strip()
    if not name_or_reference:
        raise SoundSourceError("Choose a sound from the library.")

    if name_or_reference[:6].casefold() == "sound:":
        reference = f"sound:{name_or_reference[6:]}"
    else:
        if "://" in name_or_reference or name_or_reference.startswith(("/", "\\")):
            raise SoundSourceError(
                "The selected value is not a sound library resource; URLs and file paths cannot be played by a rule. Choose a sound from the library."
            )
        matches = [
            entry
            for entry in chain(library.builtins.values(), library.resources.values())
            if entry.name.casefold() == name_or_reference.casefold()
        ]
        if not matches:
            raise SoundSourceError(
                f"No sound library entry is named {name_or_reference!r}. Choose an available sound from the library."
            )
        if len(matches) > 1:
            raise SoundSourceError(
                f"The sound name {name_or_reference!r} is ambiguous. Choose it from the sound picker."
            )
        reference = f"sound:{matches[0].id}"

    library.validate_reference(reference, continuous=False, allow_playlist=True)
    return reference
