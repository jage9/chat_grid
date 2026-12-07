"""Radio item use actions."""

from __future__ import annotations


from ....item_types import ItemUseResult
from ....protocol_models.items import WorldItem


def secondary_use_item(item: WorldItem, _nickname: str) -> ItemUseResult:
    """Speak now-playing metadata for this radio."""

    if item.params.get("enabled") is False:
        return ItemUseResult(
            self_message=f"{item.title} is off.",
            others_message="",
        )

    station_name = str(item.params.get("stationName", "")).strip()
    now_playing = str(item.params.get("nowPlaying", "")).strip()
    if now_playing and station_name:
        message = f"Playing {now_playing} from {station_name}."
    elif now_playing:
        message = f"Playing {now_playing}."
    elif station_name:
        message = f"Playing from {station_name}."
    else:
        message = "No now playing data."
    return ItemUseResult(self_message=message, others_message="")
