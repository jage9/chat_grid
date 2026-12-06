"""Serialized packet examples shared with the browser's runtime decoder."""

from typing import get_args
from types import SimpleNamespace
from app.platform_service import PlatformService
from app.rectangle_editor import public_entity
from app.models import (
    AuthRequiredPacket,
    AuthResultPacket,
    AuthPermissionsPacket,
    SessionReplacedPacket,
    LiveKitTokenPacket,
    LiveKitUnavailablePacket,
    VoiceAcousticsPacket,
    VoiceAcousticSource,
    AcousticTransmission,
    WorldAcousticSource,
    WorldAcousticsPacket,
    WorldSoundPacket,
    ItemUseSoundPacket,
    ItemClockAnnouncePacket,
    ItemPianoNoteBroadcastPacket,
    ItemSessionClosedPacket,
    ItemInteractionResultPacket,
    CommandAccessPacket,
    CommandTextResultPacket,
    CommandTextPrompt,
    Platform,
    PlatformUpsertPacket,
    RegionUpsertPacket,
    NamedRegion,
    EffectStage,
    WorldRestoredPacket,
    GridSettingsResultPacket,
    BroadcastPositionPacket,
    ItemActionResultPacket,
)


def packet(model, **values):
    """Construct through the authoritative model and its declared wire discriminator."""
    values.setdefault("type", get_args(model.model_fields["type"].annotation)[0])
    if "platform" in values:
        values["platform"] = public_entity(
            SimpleNamespace(platform_service=PlatformService(state_file=None)),
            values["platform"],
        )
    if "region" in values:
        values["region"] = public_entity(
            SimpleNamespace(platform_service=PlatformService(state_file=None)),
            values["region"],
        )
    return model(**values)


def contract_packets():
    """Exercise defaults, populated options, capabilities and request correlation."""
    plan = AcousticTransmission(
        sourceId="item:instrument",
        gain=0.5,
        lowpassHz=9000,
        sourceEnvironmentId="platform:hall",
        listenerEnvironmentId="region:lobby",
        barriers=[
            {
                "soundTransmission": 0.25,
                "occlusionLowpassHz": 900,
                "strength": 0.5,
                "phase": {
                    "id": 1,
                    "state": "opening",
                    "elapsedMs": 120,
                    "durationMs": 1000,
                },
            }
        ],
    )
    return [
        packet(AuthRequiredPacket, type="auth_required", message="Sign in"),
        packet(
            AuthResultPacket,
            type="auth_result",
            ok=False,
            message="Denied",
            clearResumeHint=True,
        ),
        packet(
            AuthResultPacket,
            type="auth_result",
            ok=True,
            message="Welcome",
            sessionToken="session",
            reconnectToken="reconnect",
            role="builder",
            voiceSendAllowed=True,
            adminMenuActions=[],
        ),
        packet(
            AuthPermissionsPacket,
            type="auth_permissions",
            role="player",
            voiceSendAllowed=False,
            commandAccess={"openChat": True, "useItem": "Use an item"},
        ),
        packet(
            SessionReplacedPacket,
        ),
        packet(
            LiveKitTokenPacket,
            type="livekit_token",
            token="token",
            url="wss://voice.example.test",
        ),
        packet(
            LiveKitUnavailablePacket,
        ),
        packet(
            VoiceAcousticsPacket,
            sources=[
                VoiceAcousticSource(id="peer", gain=0.25, lowpassHz=800, barriers=[])
            ],
            allowedListenerIds=["peer"],
        ),
        packet(
            ItemSessionClosedPacket,
            itemId="item",
            sessionId="session",
            kind="interaction",
        ),
        packet(
            ItemInteractionResultPacket,
            itemId="item",
            requestId="request",
            ok=False,
            message="Changed",
            close=True,
        ),
        packet(CommandAccessPacket, commandAccess={"openChat": True}),
        packet(
            CommandTextResultPacket,
            requestId="request",
            commandId="openChat",
            ok=True,
            prompt=CommandTextPrompt(
                title="Chat",
                label="Message",
                initial="",
                maxLength=100,
                submitLabel="Send",
            ),
        ),
        packet(
            PlatformUpsertPacket,
            type="platform_upsert",
            platform=Platform(
                id="platform",
                name="Hall",
                startX=0,
                startY=0,
                endX=5,
                endY=5,
                z=0,
                effects=[EffectStage(effect="reverb")],
                environmentPriority=2,
            ),
        ),
        packet(
            RegionUpsertPacket,
            type="region_upsert",
            region=NamedRegion(
                id="region",
                name="Hall",
                startX=0,
                startY=0,
                endX=5,
                endY=5,
                floorZ=0,
                effects=[EffectStage(effect="echo")],
                environmentPriority=3,
            ),
        ),
        packet(
            WorldRestoredPacket,
            type="world_restored",
            items=[],
            structures=[],
            regions=[],
            ambiances=[],
        ),
        packet(
            GridSettingsResultPacket,
            requestId="request",
            action="inspect",
            ok=False,
            message="Denied",
        ),
        packet(
            BroadcastPositionPacket,
            type="update_position",
            id="peer",
            x=0,
            y=0,
            z=0,
            facingDeg=0,
            acousticZoneId="floor:0",
        ),
        packet(
            ItemActionResultPacket,
            type="item_action_result",
            action="use",
            itemId="item",
            ok=False,
            message="Unavailable",
        ),
        packet(
            WorldAcousticsPacket,
            sources=[
                WorldAcousticSource(
                    **{**plan.model_dump(), "sourceId": identity},
                    id=identity,
                    x=index + 0.5,
                    y=2.25,
                    z=3.5,
                    acousticZoneId="elevator:car"
                    if identity.startswith("elevator:")
                    else "floor:3.5",
                )
                for index, identity in enumerate(
                    [
                        "item:instrument",
                        "elevator:car",
                        "ambiance:rain",
                        "peer:player",
                        "sound:step",
                    ]
                )
            ],
        ),
        packet(WorldAcousticsPacket, sources=[]),
        packet(
            VoiceAcousticsPacket,
            sources=[
                VoiceAcousticSource(**plan.model_dump(), id="player"),
            ],
            allowedListenerIds=["listener"],
        ),
        packet(VoiceAcousticsPacket, sources=[], allowedListenerIds=[]),
        packet(
            WorldSoundPacket,
            sound="/sounds/step.ogg",
            x=1,
            y=2,
            z=3,
            acousticZoneId="floor:3",
            range=15,
            actorId="player",
            gain=0.75,
            acousticPlan=plan,
        ),
        packet(
            ItemUseSoundPacket,
            itemId="instrument",
            sound="/sounds/tone.ogg",
            x=1,
            y=2,
            z=3,
            acousticZoneId="floor:3",
            range=15,
            acousticPlan=plan,
        ),
        packet(
            ItemClockAnnouncePacket,
            itemId="clock",
            sounds=["/sounds/clock.ogg"],
            x=1,
            y=2,
            z=3,
            acousticZoneId="floor:3",
            range=15,
            acousticPlan=plan,
        ),
        packet(
            ItemPianoNoteBroadcastPacket,
            itemId="instrument",
            senderId="player",
            keyId="c4",
            midi=60,
            on=True,
            instrument="piano",
            voiceMode="poly",
            octave=0,
            attack=10,
            decay=50,
            release=20,
            brightness=50,
            x=1,
            y=2,
            z=3,
            emitRange=15,
            acousticPlan=plan,
        ),
    ]


def serialized_packets():
    """Use the websocket transport's omission of absent optional fields."""
    return [
        packet.model_dump(mode="json", exclude_none=True)
        for packet in contract_packets()
    ]
