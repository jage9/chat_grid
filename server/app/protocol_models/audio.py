"""Audio packet and data contracts."""

from __future__ import annotations

from pydantic import BaseModel, ConfigDict, Field, FiniteFloat
from typing import Literal
from .common import BasePacket


class EffectStage(BaseModel):
    """One ordered effect, with normalized controls and a reversible bypass."""

    model_config = ConfigDict(extra="forbid")
    effect: Literal[
        "echo",
        "reverb",
        "flanger",
        "low_pass",
        "high_pass",
        "distortion",
        "tremolo",
        "ring_modulation",
        "wah",
        "delay",
    ]
    value: FiniteFloat = Field(default=50.0, ge=0, le=100)
    amount: FiniteFloat = Field(default=50.0, ge=0, le=100)
    bypass: bool = False


class ElevatorAcousticPhase(BaseModel):
    """A server-sampled door timeline, advanced locally after receipt."""

    id: int
    state: Literal["opening", "arriving", "closing"]
    elapsedMs: int = Field(ge=0)
    durationMs: float = Field(gt=0)


class VoiceAcousticBarrier(BaseModel):
    """One grid-selected cabin barrier, interpolated on its supplied timeline."""

    soundTransmission: float = Field(ge=0, le=1)
    occlusionLowpassHz: float = Field(ge=20, le=20_000)
    strength: float = Field(ge=0, le=1)
    phase: ElevatorAcousticPhase | None = None


class VoiceAcousticSource(BaseModel):
    """An eligible microphone source and its grid-owned transmission plan."""

    id: str
    gain: float = Field(ge=0, le=1)
    lowpassHz: float = Field(ge=20, le=20_000)
    barriers: list[VoiceAcousticBarrier]


class VoiceAcousticsPacket(BasePacket):
    """Replace a listener's eligible sources and a publisher's allowed listeners."""

    type: Literal["voice_acoustics"] = "voice_acoustics"
    sources: list[VoiceAcousticSource]
    allowedListenerIds: list[str]


class ItemSoundPlayback(BaseModel):
    """Current server-selected source and timing for a placed item."""

    kind: Literal["recording", "stream", "playlist"]
    url: str | None = None
    entryKind: Literal["recording", "stream"] | None = None
    sequence: int | None = None
    actionRevision: int | None = None
    elapsedMs: int = 0
    duration: float | None = None
    entryName: str | None = None
    repeat: Literal["off", "one", "all"] | None = None
    shuffle: bool | None = None


class ItemUseSoundPacket(BasePacket):
    type: Literal["item_use_sound"]
    itemId: str
    sound: str
    x: int
    y: int
    z: int
    acousticZoneId: str
    range: int | None = None


class WorldSoundPacket(BasePacket):
    """One server-validated positional sound emitted by world geometry."""

    type: Literal["world_sound"]
    sound: str
    x: int
    y: int
    z: int
    acousticZoneId: str
    range: int | None = None
    doorOrientation: Literal["horizontal", "vertical"] | None = None
    actorId: str | None = None
    localFeedback: bool = False
    gain: float = 1.0


class ItemClockAnnouncePacket(BasePacket):
    type: Literal["item_clock_announce"]
    itemId: str
    sounds: list[str]
    x: int
    y: int
    z: int
    acousticZoneId: str
    range: int | None = None


class ItemPianoNoteBroadcastPacket(BasePacket):
    type: Literal["item_piano_note"]
    itemId: str
    senderId: str
    keyId: str
    midi: int = Field(ge=0, le=127)
    on: bool
    instrument: str
    voiceMode: Literal["mono", "poly"]
    octave: int = Field(ge=-2, le=2)
    attack: int = Field(ge=0, le=100)
    decay: int = Field(ge=0, le=100)
    release: int = Field(ge=0, le=100)
    brightness: int = Field(ge=0, le=100)
    x: int
    y: int
    z: int
    emitRange: int = Field(ge=1)
