"""Run a disposable grid for browser tests.

Every run starts from an empty temporary data directory with two admin accounts.
LiveKit is enabled only when LIVEKIT_URL, LIVEKIT_API_KEY and LIVEKIT_API_SECRET
are set.
"""

import asyncio
import logging
import os
from pathlib import Path
import tempfile

from app.config import RateLimitsConfigSection
from app.server import SignalingServer


def main() -> None:
    """Start the grid on CHGRID_E2E_PORT until the test runner stops it."""
    logging.basicConfig(level=logging.WARNING)
    root = Path(tempfile.mkdtemp(prefix="chgrid-e2e-"))
    server = SignalingServer(
        "127.0.0.1",
        int(os.environ["CHGRID_E2E_PORT"]),
        None,
        None,
        auth_db_path=root / "state.db",
        state_file=root / "world.json",
        auth_token_hash_secret="e2e-secret",
        host_origin=os.environ["CHGRID_E2E_ORIGIN"],
        grid_name="Browser test grid",
        # The chat history scenario submits six messages without pacing them.
        rate_limits=RateLimitsConfigSection(chat_messages=6),
        # A short hearing range keeps voice tests' walks brief.
        hearing_radius=6,
        structure_presets={
            preset: {
                "title": preset.title(),
                "movementBlocked": True,
                "soundTransmission": transmission,
                "occlusionLowpassHz": 800,
                "contactSound": "/sounds/wall.ogg",
            }
            for preset, transmission in (("brick", 0.0), ("curtain", 0.5))
        },
        livekit_url=os.getenv("LIVEKIT_URL"),
        livekit_api_key=os.getenv("LIVEKIT_API_KEY"),
        livekit_api_secret=os.getenv("LIVEKIT_API_SECRET"),
    )
    password = os.environ["CHGRID_E2E_PASSWORD"]
    server.auth_service.bootstrap_admin("tester", password)
    # A second admin lets one session change state under another's open editor.
    server.auth_service.register("helper", password, role="admin")
    # A creator who cannot edit new items still has the Add item command.
    server.auth_service.create_role("maker")
    server.auth_service.set_role_permission("maker", "item.create", True)
    asyncio.run(server.start())


if __name__ == "__main__":
    main()
