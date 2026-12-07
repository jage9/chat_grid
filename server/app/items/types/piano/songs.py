"""Durable recorded-song storage owned by the piano package."""

from copy import deepcopy
import json
import logging
from pathlib import Path

from ....state_files import read_state_text, set_aside_unreadable, write_json_atomic
from ....world_dataset import ItemDataset

LOGGER = logging.getLogger(__name__)


class PianoSongs:
    """Keep recordings in one store across runtime restarts and world generations."""

    def __init__(self, state_file: Path | None) -> None:
        self.state_file = state_file
        self.songs: dict[str, dict] = {}
        if state_file is None:
            return
        try:
            text = read_state_text(state_file)
            if text is not None:
                self.restore_state(json.loads(text))
                LOGGER.info(
                    "loaded %d persisted piano songs from %s",
                    len(self.songs),
                    state_file,
                )
        except Exception as exc:
            if not set_aside_unreadable(state_file, exc):
                self.state_file = None

    def restore_state(self, raw: object) -> None:
        """Validate the complete recording registry before replacing the live selections."""
        if not isinstance(raw, dict):
            raise ValueError("Piano song state must be an object.")
        loaded: dict[str, dict] = {}
        for song_id, payload in raw.items():
            if not isinstance(song_id, str) or not song_id.strip():
                raise ValueError("Piano song ids must be non-empty text.")
            if not isinstance(payload, dict):
                raise ValueError(f"Piano song {song_id} must be an object.")
            loaded[song_id] = deepcopy(payload)
        self.songs = loaded

    def dump_state(self) -> dict[str, dict]:
        """Snapshot the recordings for an ordinary save or checkpoint."""
        return deepcopy(self.songs)

    def save(self) -> bool:
        """Save atomically and report failure to recording or duplicate operations."""
        if self.state_file is None:
            return True
        try:
            write_json_atomic(self.state_file, self.dump_state())
            return True
        except Exception as exc:
            LOGGER.warning(
                "failed to persist piano songs to %s: %s", self.state_file, exc
            )
            return False


def missing_recordings(candidate: dict[str, object]) -> list[str]:
    """Describe piano references whose recording is absent in a staged checkpoint."""
    items, songs = candidate.get("items"), candidate.get(PIANO_SONGS.name)
    if not isinstance(items, list) or not isinstance(songs, dict):
        return []
    warnings = []
    for item in items:
        song_id = str(item.get("params", {}).get("songId", ""))
        if (
            item.get("type") == "piano"
            and song_id.startswith("item:")
            and song_id not in songs
        ):
            warnings.append(f"Missing recorded song for {item['title']}.")
    return warnings


PIANO_SONGS = ItemDataset(
    "piano_songs", PianoSongs, missing_recordings, label="recorded songs"
)
