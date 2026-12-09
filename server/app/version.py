"""Load the grid release, the published web app build and the oldest build the grid accepts."""

from __future__ import annotations

from dataclasses import dataclass
import re
from pathlib import Path

VERSION_FILE = Path(__file__).resolve().parents[2] / "client" / "public" / "version.js"


@dataclass(frozen=True)
class ReleaseVersions:
    """The three release numbers, each a semantic version such as 0.3.10.

    `server` is the grid's release; `client` the web app build published with
    it; `min_client` the oldest web app build that can still use this grid.
    """

    server: str = ""
    client: str = ""
    min_client: str = ""

    def handshake(self) -> dict[str, str]:
        """The values advertised before login and in welcome, leaving out unknown ones."""
        values = {
            "serverVersion": self.server,
            "clientVersion": self.client,
            "minClientVersion": self.min_client,
        }
        return {key: value for key, value in values.items() if value}


def load_release_versions(source: Path = VERSION_FILE) -> ReleaseVersions:
    """Read version.js; a missing client or minimum value falls back to the server's."""
    try:
        text = source.read_text(encoding="utf-8")
    except OSError:
        return ReleaseVersions()

    def value(name: str) -> str:
        found = re.search(rf'\b{name}\s*=\s*"([^"]+)"', text)
        return found.group(1).strip() if found else ""

    server = value("CHGRID_VERSION")
    client = value("CHGRID_CLIENT_VERSION") or server
    return ReleaseVersions(server, client, value("CHGRID_MIN_CLIENT_VERSION") or client)


def describe_release(release: ReleaseVersions) -> str:
    """The version command's reply, naming the server and web app releases apart."""
    text = f"Server version: {release.server or 'unknown'}."
    if release.client:
        text += f" Web app version: {release.client}"
        if release.min_client and release.min_client != release.client:
            text += f", oldest supported {release.min_client}"
        text += "."
    return text
