"""Audio packet and data contracts."""

from __future__ import annotations

from itertools import count

from pydantic import BaseModel, ConfigDict, Field, FiniteFloat
from typing import Literal
from .common import BasePacket

# Playback leases never survive a connection or process. Keep IDs unique across
# all event types, worlds and restores in this process without random wire entropy.
_PLAYBACK_IDS = count(1)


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


class WorldSoundInterestPacket(BasePacket):
    """Claim or release only a playback instance issued to this current session."""

    type: Literal["world_sound_interest"]
    playbackId: str = Field(min_length=1, max_length=128)
    action: Literal["begin", "release"]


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


class AudioPosition(BaseModel):
    """Precise geometry on a fractional step, separate from the movement cell."""

    x: FiniteFloat
    y: FiniteFloat
    z: FiniteFloat


class AcousticSource(BaseModel):
    """Grid-owned transmission shared by voice and world sounds."""

    sourceEnvironmentId: str | None = None
    listenerEnvironmentId: str | None = None
    id: str
    gain: float = Field(ge=0, le=1)
    lowpassHz: float = Field(ge=20, le=20_000)
    barriers: list[VoiceAcousticBarrier]


class VoiceAcousticSource(AcousticSource):
    """An eligible microphone with an exact pose when the cell is insufficient."""

    position: AudioPosition | None = None


class VoicePaRoute(BaseModel):
    """One talker a listener hears through the PA, and where it plays from.

    ``sourceId`` is a speaker's emitted-sound source in the listener's world
    acoustics; None plays the talker evenly around the listener, as a region
    PA does. ``gain`` is how strongly the microphone picks the talker up.
    """

    talkerId: str
    sourceId: str | None = None
    gain: float = Field(ge=0, le=1)


class VoiceAcousticsPacket(BasePacket):
    """Replace a listener's eligible sources and a publisher's allowed listeners."""

    type: Literal["voice_acoustics"] = "voice_acoustics"
    sources: list[VoiceAcousticSource]
    allowedListenerIds: list[str]
    paRoutes: list[VoicePaRoute] = Field(default_factory=list)


class WorldAcousticSource(AcousticSource):
    """Stable continuous source anchor with its listener-specific resolved position."""

    x: float
    y: float
    z: float
    acousticZoneId: str


class AudioListenerContext(BaseModel):
    """Presence replaces context, clearing any omitted ID or precise pose."""

    environmentId: str | None = None
    position: AudioPosition | None = None


class WorldAcousticsPacket(BasePacket):
    """Apply continuous acoustic entry deltas; reset replaces an old connection/world."""

    type: Literal["world_acoustics"] = "world_acoustics"
    reset: bool = False
    upserts: list[WorldAcousticSource]
    removedIds: list[str]
    listenerContext: AudioListenerContext | None = None
    # Sent once before a teleport starts: anchors to open in advance for the trip.
    preparedIds: list[str] | None = None


class ItemSoundPlayback(BaseModel):
    """Current server-selected source and timing for a placed item."""

    kind: Literal["recording", "stream", "playlist", "pa"]
    url: str | None = None
    # The library ID of a PA channel, whose live microphones the item plays.
    channelId: str | None = None
    entryKind: Literal["recording", "stream"] | None = None
    sequence: int | None = None
    actionRevision: int | None = None
    elapsedMs: int = 0
    duration: float | None = None
    entryName: str | None = None
    gain: float | None = None
    repeat: Literal["off", "one", "all"] | None = None
    shuffle: bool | None = None


class WorldSoundEvent(BasePacket):
    """Process-unique playback identity; admission is scoped to the current connection."""

    x: int | FiniteFloat
    y: int | FiniteFloat
    z: int | FiniteFloat
    acousticZoneId: str
    range: int | None = None
    sourceEnvironmentId: str | None = None
    listenerEnvironmentId: str | None = None
    playbackId: str = Field(default_factory=lambda: format(next(_PLAYBACK_IDS), "x"))
    acousticAdmission: Literal["accepted", "denied"] | None = None
    acousticPlan: WorldAcousticSource | None = None


class WorldSoundInterestResultPacket(BasePacket):
    """Reject an expired, unauthorized or old-session claim without blocking startup."""

    type: Literal["world_sound_interest_result"] = "world_sound_interest_result"
    playbackId: str
    action: Literal["begin", "release"]
    accepted: bool


class ItemUseSoundPacket(WorldSoundEvent):
    type: Literal["item_use_sound"]
    itemId: str
    sound: str
    gain: float | None = None


class WorldSoundPacket(WorldSoundEvent):
    """One server-validated positional sound emitted by world geometry."""

    type: Literal["world_sound"]
    sound: str
    doorOrientation: Literal["horizontal", "vertical"] | None = None
    actorId: str | None = None
    localFeedback: bool = False
    gain: float = 1.0


class ItemClockAnnouncePacket(WorldSoundEvent):
    type: Literal["item_clock_announce"]
    itemId: str
    sounds: list[str]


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
