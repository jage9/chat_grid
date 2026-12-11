"""Release numbers: the grid's, the published web app build and the oldest accepted build."""

from pathlib import Path

from app.version import ReleaseVersions, describe_release, load_release_versions


def test_shipped_client_floor_includes_contents():
    release = load_release_versions()
    minimum = tuple(map(int, release.min_client.split(".")))
    published = tuple(map(int, release.client.split(".")))
    assert (0, 3, 125) <= minimum <= published


def test_version_file_values_and_fallbacks(tmp_path: Path):
    source = tmp_path / "version.js"
    source.write_text(
        'window.CHGRID_VERSION = "0.3.12";\n'
        'window.CHGRID_CLIENT_VERSION = "0.3.11";\n'
        'window.CHGRID_MIN_CLIENT_VERSION = "0.3.9";\n'
    )
    release = load_release_versions(source)
    assert release == ReleaseVersions("0.3.12", "0.3.11", "0.3.9")
    assert release.handshake() == {
        "serverVersion": "0.3.12",
        "clientVersion": "0.3.11",
        "minClientVersion": "0.3.9",
    }
    assert describe_release(release) == (
        "Server version: 0.3.12. Web app version: 0.3.11, oldest supported 0.3.9."
    )
    # Only the grid's number given: the web app matches it.
    source.write_text('window.CHGRID_VERSION = "0.4.0";\n')
    assert load_release_versions(source) == ReleaseVersions("0.4.0", "0.4.0", "0.4.0")
    assert load_release_versions(tmp_path / "missing.js") == ReleaseVersions()
