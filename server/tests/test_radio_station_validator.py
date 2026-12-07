from __future__ import annotations

import pytest

from app.item_service import ItemService
from app.item_type_handlers import get_item_type_handler

validate_update = get_item_type_handler("radio_station").validate_update


@pytest.mark.parametrize(
    "stream_url", ["/sounds/music.ogg", "https://example.com/music.ogg?version=2"]
)
def test_radio_accepts_ogg_file_urls(world, stream_url) -> None:
    """Ogg file playback uses the same media reference rules as other audio."""
    client = world.connect("tester", client_id="u1")
    item = ItemService().default_item(client, "radio_station")
    validated = validate_update(item, {**item.params, "emitSound": stream_url})
    assert validated["emitSound"] == stream_url.removeprefix("/")


def test_radio_validator_preserves_readonly_metadata_fields(tmp_path, world) -> None:
    service = ItemService(state_file=tmp_path / "items.json")
    client = world.connect("tester", client_id="u1")
    item = service.default_item(client, "radio_station")
    item.params["stationName"] = "Original Station"
    item.params["nowPlaying"] = "Original Song"

    next_params = {
        **item.params,
        "stationName": "Injected",
        "nowPlaying": "Injected Song",
        "emitVolume": 60,
    }
    validated = validate_update(item, next_params)

    assert validated["emitVolume"] == 60
    assert validated["stationName"] == "Original Station"
    assert validated["nowPlaying"] == "Original Song"
