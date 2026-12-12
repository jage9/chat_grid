"""Validate uploaded recordings and public sound links."""

from __future__ import annotations

from http.client import HTTPException, HTTPResponse
from io import BytesIO
from time import monotonic
from ipaddress import ip_address
import math
from pathlib import Path
import re
from typing import Literal
from urllib.parse import parse_qsl, urlencode, urljoin, urlsplit, urlunsplit
import wave

from pydantic import BaseModel, Field
from mutagen import File as audio_file, MutagenError  # type: ignore[import-untyped]

from .network_security import MediaResolutionError, open_validated_public_url

SoundKind = Literal["recording", "stream", "playlist"]
MAX_URL_LENGTH = 2048
MAX_PLAYLIST_BYTES = 128 * 1024
MAX_PLAYLIST_ENTRIES = 100
RECORDING_SUFFIXES = (".mp3", ".wav", ".ogg", ".opus", ".flac", ".m4a", ".aac", ".webm")
UPLOAD_AUDIO_TYPES = {
    "AAC": "audio/aac",
    "FLAC": "audio/flac",
    "MP3": "audio/mpeg",
    "MP4": "audio/mp4",
    "OggFLAC": "audio/ogg",
    "OggOpus": "audio/ogg",
    "OggVorbis": "audio/ogg",
    "WAVE": "audio/wav",
}


RECORDING_INSPECTION_MAX_BYTES = 25_000_000
RECORDING_INSPECTION_TIMEOUT_S = 8.0


def read_until(response: HTTPResponse, count: int, deadline: float) -> bytes:
    """Bound both byte count and elapsed time for upstream audio reads."""

    result = bytearray()
    while len(result) < count:
        if monotonic() >= deadline:
            raise TimeoutError("Audio source read timed out.")
        chunk = response.read1(min(65_536, count - len(result)))
        if not chunk:
            break
        result.extend(chunk)
    return bytes(result)


def recording_duration(url: str) -> float | None:
    """Measure a bounded recording without retaining its bytes or trusting a listener."""

    deadline = monotonic() + RECORDING_INSPECTION_TIMEOUT_S
    try:
        with open_validated_public_url(url, timeout=3) as (
            _,
            response,
        ):
            if response.status != 200:
                return None
            advertised_length = response.headers.get("Content-Length", "")
            if (
                advertised_length.isdecimal()
                and int(advertised_length) > RECORDING_INSPECTION_MAX_BYTES
            ):
                return None
            data = read_until(response, RECORDING_INSPECTION_MAX_BYTES + 1, deadline)
            if len(data) > RECORDING_INSPECTION_MAX_BYTES:
                return None
            if advertised_length.isdecimal() and len(data) != int(advertised_length):
                return None
        recording = audio_file(BytesIO(data))
        duration = (
            float(getattr(recording.info, "length", 0))
            if recording is not None
            else 0.0
        )
        return duration if math.isfinite(duration) and 0 < duration <= 86400 else None
    except (OSError, ValueError, MutagenError, EOFError, HTTPException):
        return None


class SoundSourceError(ValueError):
    """Describe a source that cannot be saved."""


class SoundSourceUnavailable(SoundSourceError):
    """Describe a temporarily unreachable source."""


class PlaylistEntry(BaseModel):
    """One playable target, optionally with the duration declared by the playlist."""

    title: str = Field(min_length=1, max_length=120)
    url: str = Field(min_length=1, max_length=MAX_URL_LENGTH)
    kind: Literal["recording", "stream"]
    duration: float | None = Field(default=None, gt=0, le=86400)
    gain: float | None = Field(default=None, ge=0, le=1, allow_inf_nan=False)


def public_sound_url(value: str) -> str:
    """Validate public HTTP and HTTPS sound links and normalize Dropbox shares."""
    value = value.strip()
    try:
        parts = urlsplit(value)
        host = parts.hostname
        parts.port
    except ValueError as exc:
        raise SoundSourceError("Enter a valid public HTTP or HTTPS link.") from exc
    if (
        not host
        or parts.scheme not in {"http", "https"}
        or parts.username is not None
        or parts.password is not None
        or len(value) > MAX_URL_LENGTH
        or any(char.isspace() or ord(char) < 32 for char in value)
        or "\\" in value
    ):
        raise SoundSourceError("Enter a valid public HTTP or HTTPS link.")
    try:
        literal = ip_address(host)
    except ValueError:
        literal = None
    if literal is not None and not literal.is_global:
        raise SoundSourceError("Sound links must point to a public server.")
    if host in {"www.dropbox.com", "dropbox.com"} and parts.path.startswith(
        ("/s/", "/scl/fi/")
    ):
        query = [
            (key, value)
            for key, value in parse_qsl(parts.query, keep_blank_values=True)
            if key not in {"raw", "dl"}
        ]
        query.append(("raw", "1"))
        return urlunsplit(parts._replace(query=urlencode(query), fragment=""))
    return value if parts.scheme == "http" else urlunsplit(parts._replace(fragment=""))


def recording_mime(header: bytes) -> str:
    """Identify browser audio formats from file headers."""
    if header[:4] == b"OggS" and (
        b"OpusHead" in header[:128] or b"\x01vorbis" in header[:128]
    ):
        return "audio/ogg"
    if header[:4] == b"RIFF" and header[8:12] == b"WAVE":
        return "audio/wav"
    if header[:4] == b"fLaC":
        return "audio/flac"
    if header[4:8] == b"ftyp" and header[8:12] in {
        b"M4A ",
        b"M4B ",
        b"mp42",
        b"isom",
        b"mp41",
    }:
        return "audio/mp4"
    if header.startswith(b"ID3") or (
        len(header) >= 2 and header[0] == 255 and header[1] & 0xE0 == 0xE0
    ):
        return "audio/mpeg"
    if header.startswith(b"\x1a\x45\xdf\xa3") and b"A_OPUS" in header:
        return "audio/webm"
    raise SoundSourceError("This file does not contain a supported audio format.")


def inspect_upload(path: Path) -> tuple[str, float]:
    """Verify that an uploaded file contains finite audio and return its media MIME."""
    try:
        recording = audio_file(path)
        if recording is None:
            raise ValueError("Audio container is missing.")
        mime = UPLOAD_AUDIO_TYPES.get(type(recording).__name__)
        duration = getattr(recording.info, "length", 0)
        if not mime or not math.isfinite(duration) or duration <= 0:
            raise ValueError("Audio frames are missing.")
        if mime == "audio/wav":
            with wave.open(str(path), "rb") as stream:
                total_samples = stream.getnframes()
                frame_bytes = stream.getnchannels() * stream.getsampwidth()
                stream.setpos(total_samples - 1)
                if len(stream.readframes(1)) != frame_bytes:
                    raise ValueError("Audio frames are truncated.")
        return mime, float(duration)
    except (MutagenError, ValueError, EOFError, wave.Error) as exc:
        raise SoundSourceError(
            "The upload is incomplete or is not a supported audio file. Use MP3, Ogg, WAV, FLAC, or M4A."
        ) from exc


def playlist_entries(data: bytes, *, base: str = "") -> list[PlaylistEntry]:
    """Read an M3U or PLS station list with public URLs and declared durations."""
    if len(data) > MAX_PLAYLIST_BYTES:
        raise SoundSourceError("The playlist file is too large.")
    try:
        lines = data.decode("utf-8-sig").splitlines()
    except UnicodeError as exc:
        raise SoundSourceError("Save the playlist as UTF-8 and try again.") from exc
    lines = [line.strip() for line in lines if line.strip()]
    if not lines:
        raise SoundSourceError("This playlist is empty.")
    rows: list[tuple[int, str, str, str]] = []
    if lines[0].lower() == "[playlist]":
        entries: dict[int, dict[str, str]] = {}
        for line in lines[1:]:
            match = re.fullmatch(
                r"(file|title|length)([1-9][0-9]{0,3})=(.*)", line, re.IGNORECASE
            )
            if match:
                key, index, value = match.groups()
                entries.setdefault(int(index), {})[key.lower()] = value.strip()
        for index, values in sorted(entries.items()):
            if "file" in values:
                rows.append(
                    (
                        index,
                        values["file"],
                        values.get("title", ""),
                        values.get("length", ""),
                    )
                )
    else:
        if any(line.upper().startswith("#EXT-X-") for line in lines):
            raise SoundSourceError(
                "This is an HLS manifest. Add its URL as a live stream."
            )
        title = length = ""
        for index, line in enumerate(lines, 1):
            if line.upper().startswith("#EXTINF:"):
                length, _, title = line[8:].partition(",")
            elif not line.startswith("#"):
                rows.append((index, line, title, length))
                title = length = ""
    if not rows:
        raise SoundSourceError("This playlist contains no playable entries.")
    if len(rows) > MAX_PLAYLIST_ENTRIES:
        raise SoundSourceError(
            f"Use at most {MAX_PLAYLIST_ENTRIES} entries per playlist."
        )
    parsed: list[PlaylistEntry] = []
    for index, value, title, length in rows:
        try:
            # A linked playlist may use a relative URL. An upload has no URL base.
            url = public_sound_url(urljoin(base, value) if base else value)
        except SoundSourceError as exc:
            raise SoundSourceError(
                f"Playlist entry {index} needs a public HTTP or HTTPS audio URL."
            ) from exc
        try:
            duration = float(length)
        except ValueError:
            duration = 0
        kind: Literal["recording", "stream"] = "stream"
        if 0 < duration <= 86400 or (
            duration >= 0 and urlsplit(url).path.lower().endswith(RECORDING_SUFFIXES)
        ):
            kind = "recording"
        parsed.append(
            PlaylistEntry(
                title=(title.strip() or urlsplit(url).hostname or f"Entry {index}")[
                    :120
                ],
                url=url,
                kind=kind,
                duration=duration if 0 < duration <= 86400 else None,
            )
        )
    return parsed


def probe_sound(url: str, kind: SoundKind) -> tuple[str, list[PlaylistEntry]]:
    """Check an accepted source using its original transport and validated redirects."""
    try:
        with open_validated_public_url(
            public_sound_url(url),
            headers={"User-Agent": "ChatGrid sound source check"},
            timeout=3,
        ) as (resolved_url, response):
            if response.status in (401, 403):
                raise SoundSourceError(
                    "This link requires permission. Enable public access or upload the file."
                )
            if response.status in (408, 429) or response.status >= 500:
                raise SoundSourceUnavailable(
                    "The audio host is temporarily unavailable."
                )
            if response.status not in (200, 206):
                raise SoundSourceError(
                    f"The audio host returned HTTP {response.status}."
                )
            content_type = (
                (response.getheader("Content-Type") or "").lower().split(";", 1)[0]
            )
            if content_type in {"text/html", "application/xhtml+xml"}:
                raise SoundSourceError(
                    "This link opens a web page. Use a public audio link instead."
                )
            if kind == "playlist":
                return resolved_url, playlist_entries(
                    response.read(MAX_PLAYLIST_BYTES + 1), base=resolved_url
                )
            if kind == "stream" and content_type.startswith("audio/"):
                return resolved_url, []
            recording_mime(response.read(4096))
            return resolved_url, []
    except (HTTPException, OSError, MediaResolutionError) as exc:
        raise SoundSourceUnavailable(
            "The audio host did not respond. Check the link and try again."
        ) from exc
    except SoundSourceError:
        raise
    except ValueError as exc:
        raise SoundSourceError(str(exc)) from exc
