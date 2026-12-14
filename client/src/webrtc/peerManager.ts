import {
  ConnectionState,
  LocalAudioTrack,
  type ParticipantTrackPermission,
  type RemoteParticipant,
  type RemoteTrack,
  type RemoteTrackPublication,
  Room,
  RoomEvent,
  Track,
} from 'livekit-client';
import { AudioEngine, type SpatialPeerRuntime } from '../audio/audioEngine';
import type { RemoteUser, VoiceAcousticSource } from '../network/protocol';
import { SPATIAL_RAMP_SECONDS } from '../audio/spatial';
import { voiceAcousticMix } from '../audio/voiceAcoustics';

export type PeerRuntime = SpatialPeerRuntime & {
  id: string;
  userId?: string | null;
  acousticZoneId: string;
  remoteStream?: MediaStream;
};

type StatusHandler = (message: string) => void;

const RECOVERY_DELAYS_MS = [2_000, 4_000, 8_000] as const;
const RECOVERY_FAILURE_STATUS = 'Voice unavailable. Disconnect and connect to retry.';

// LiveKit sends a request on every setSubscribed call, even while the first is pending.
function syncSubscription(publication: RemoteTrackPublication, desired: boolean): void {
  if (publication.isDesired !== desired) publication.setSubscribed(desired);
}

/** Owns the LiveKit room and maps its audio tracks to grid participants. */
export class PeerManager {
  private readonly peers = new Map<string, PeerRuntime>();
  private readonly pendingRemoteStreams = new Map<string, MediaStream>();
  private readonly pendingUnsubscriptions = new Map<string, ReturnType<typeof setTimeout>>();
  private outputDeviceId = '';
  private room: Room | null = null;
  private localTrack: LocalAudioTrack | null = null;
  private outboundTrack: MediaStreamTrack | null = null;
  private recoveryTimer: ReturnType<typeof setTimeout> | null = null;
  private recoveryAttempts = 0;
  private recoveryFailureReported = false;
  private recovering = false;
  private voiceMuteResolver: (peer: PeerRuntime) => boolean = () => false;
  private voiceAcoustics = new Map<string, VoiceAcousticSource>();
  private channelTalkers = new Set<string>();
  private speakingReporter: (speaking: boolean) => void = () => {};
  private localSpeaking = false;
  private localVoiceEnabled = true;
  private speakingTimer: ReturnType<typeof setInterval> | null = null;
  private allowedListenerIds: string[] = [];
  private voiceAcousticsReceivedAt = 0;
  private appliedPublisherPermissionIds: string[] | null = null;

  constructor(
    private readonly audio: AudioEngine,
    private readonly status: StatusHandler,
    private readonly recovery: {
      isSessionRunning: () => boolean;
      requestToken: () => void;
    },
  ) {}

  getPeer(id: string): PeerRuntime | undefined {
    return this.peers.get(id);
  }

  getPeers(): Iterable<PeerRuntime> {
    return this.peers.values();
  }

  /** Join with fresh credentials; return false if cleanup or another join supersedes it. */
  async connectToRoom(url: string, token: string): Promise<boolean> {
    this.clearRecoveryTimer();
    if (!this.recovery.isSessionRunning()) return false;
    this.releaseRoom();

    const room = new Room({
      audioOutput: { deviceId: this.outputDeviceId || undefined },
      stopLocalTrackOnUnpublish: false,
    });
    this.appliedPublisherPermissionIds = [];
    room.localParticipant.setTrackSubscriptionPermissions(false, []);
    this.localSpeaking = false;
    // LiveKit's own speaking detection; the grid uses it only for microphone ducking.
    room.on(RoomEvent.ActiveSpeakersChanged, (speakers: readonly unknown[]) => {
      if (this.room !== room) return;
      this.reportSpeaking(this.localVoiceEnabled && speakers.includes(room.localParticipant));
    });
    room.on(
      RoomEvent.TrackSubscribed,
      (track: RemoteTrack, publication: RemoteTrackPublication, participant: RemoteParticipant) => {
        if (track.kind !== Track.Kind.Audio || !track.mediaStreamTrack) return;
        if (!this.voiceAcoustics.has(participant.identity) && !this.channelTalkers.has(participant.identity)) {
          syncSubscription(publication, false);
          return;
        }
        this.setRemoteStream(participant.identity, new MediaStream([track.mediaStreamTrack]));
      },
    );
    room.on(
      RoomEvent.TrackPublished,
      (publication: RemoteTrackPublication, participant: RemoteParticipant) => {
        if (publication.kind !== Track.Kind.Audio) return;
        const peer = this.peers.get(participant.identity);
        syncSubscription(publication, Boolean(peer && this.shouldSubscribe(peer)));
      },
    );
    room.on(
      RoomEvent.TrackUnsubscribed,
      (_track: RemoteTrack, _publication: RemoteTrackPublication, participant: RemoteParticipant) => {
        this.clearRemoteStream(participant.identity);
      },
    );
    room.on(RoomEvent.ParticipantDisconnected, (participant: RemoteParticipant) => {
      this.clearRemoteStream(participant.identity);
    });
    room.on(RoomEvent.Reconnecting, () => this.status('Voice reconnecting...'));
    room.on(RoomEvent.Reconnected, async () => {
      if (this.room !== room || !this.recovery.isSessionRunning()) return;
      try {
        this.syncSubscriptions();
        await this.publishOutboundTrack();
        if (this.room === room && this.recovery.isSessionRunning()) {
          this.status('Voice reconnected.');
        }
      } catch {
        if (this.room !== room || !this.recovery.isSessionRunning()) return;
        this.releaseRoom();
        this.scheduleRecovery();
      }
    });
    room.on(RoomEvent.Disconnected, () => {
      if (this.room !== room) return;
      this.releaseRoom();
      this.scheduleRecovery();
    });

    this.room = room;
    try {
      await room.connect(url, token, { autoSubscribe: false });
      if (this.room !== room) {
        void room.disconnect(false);
        return false;
      }
      this.syncSubscriptions();
      await this.publishOutboundTrack();
      if (this.room !== room) return false;
      if (this.recovering) this.status('Voice reconnected.');
      this.recovering = false;
      this.recoveryAttempts = 0;
      this.recoveryFailureReported = false;
      return true;
    } catch (error) {
      if (this.room !== room) return false;
      this.releaseRoom();
      this.scheduleRecovery();
      throw error;
    }
  }

  /** Ensure a grid participant exists before attaching their LiveKit track. */
  ensurePeer(targetId: string, userData: Partial<RemoteUser>): PeerRuntime {
    const existing = this.peers.get(targetId);
    const peer: PeerRuntime = existing ?? {
      id: targetId,
      userId: userData.userId,
      nickname: userData.nickname ?? 'user...',
      x: userData.x ?? 20,
      y: userData.y ?? 20,
      z: userData.z ?? 0,
      acousticZoneId: userData.acousticZoneId ?? `floor:${userData.z ?? 0}`,
      acousticGain: 0,
      listenGain: 1,
    };
    if (existing) {
      peer.x = userData.x ?? peer.x;
      peer.y = userData.y ?? peer.y;
      peer.z = userData.z ?? peer.z;
      peer.acousticZoneId = userData.acousticZoneId ?? peer.acousticZoneId;
    }
    if (userData.userId !== undefined) peer.userId = userData.userId;
    this.applyVoiceAcoustics(peer);
    peer.voiceMuted = this.voiceMuteResolver(peer);
    this.peers.set(targetId, peer);
    const pending = this.pendingRemoteStreams.get(targetId);
    if (pending && peer.userId !== undefined) {
      this.pendingRemoteStreams.delete(targetId);
      if (this.shouldSubscribe(peer)) {
        this.attachRemoteStream(peer, pending);
      }
    }
    if (!existing) this.syncParticipantSubscription(targetId);
    return peer;
  }

  /** Replace the processed microphone track published to LiveKit. */
  async replaceOutgoingTrack(stream: MediaStream): Promise<void> {
    this.outboundTrack = stream.getAudioTracks()[0] ?? null;
    await this.publishOutboundTrack();
  }

  removePeer(id: string): void {
    this.cancelUnsubscription(id);
    const peer = this.peers.get(id);
    if (peer) {
      this.audio.cleanupPeerAudio(peer);
      this.peers.delete(id);
    }
    this.pendingRemoteStreams.delete(id);
    this.voiceAcoustics.delete(id);
    this.allowedListenerIds = this.allowedListenerIds.filter(listenerId => listenerId !== id);
    this.syncPublisherPermissions();
  }

  cleanupAll(): void {
    this.clearRecoveryTimer();
    this.recovering = false;
    this.recoveryAttempts = 0;
    this.recoveryFailureReported = false;
    this.releaseRoom();
    for (const id of Array.from(this.peers.keys())) this.removePeer(id);
    this.pendingRemoteStreams.clear();
    this.voiceAcoustics.clear();
    this.channelTalkers.clear();
    this.allowedListenerIds = [];
    this.outboundTrack = null;
  }

  private clearRecoveryTimer(): void {
    if (this.recoveryTimer !== null) clearTimeout(this.recoveryTimer);
    this.recoveryTimer = null;
  }

  private scheduleRecovery(): void {
    if (!this.recovery.isSessionRunning()) return;
    if (!this.recovering) {
      this.status('Voice reconnecting...');
      this.recovering = true;
      this.recoveryAttempts = 0;
      this.recoveryFailureReported = false;
    }
    if (this.recoveryTimer !== null || this.recoveryFailureReported) return;
    if (this.recoveryAttempts >= RECOVERY_DELAYS_MS.length) {
      this.reportRecoveryFailure();
      return;
    }

    const delayMs = RECOVERY_DELAYS_MS[this.recoveryAttempts];
    this.recoveryTimer = setTimeout(() => {
      this.recoveryTimer = null;
      if (!this.recovery.isSessionRunning()) return;
      if (!this.recovering || this.recoveryAttempts >= RECOVERY_DELAYS_MS.length) return;
      this.recoveryAttempts += 1;
      if (this.recoveryAttempts < RECOVERY_DELAYS_MS.length) {
        this.scheduleRecovery();
      } else {
        this.recoveryTimer = setTimeout(() => {
          this.recoveryTimer = null;
          if (this.recovery.isSessionRunning() && this.recovering) this.reportRecoveryFailure();
        }, RECOVERY_DELAYS_MS[RECOVERY_DELAYS_MS.length - 1]);
      }
      this.recovery.requestToken();
    }, delayMs);
  }

  private reportRecoveryFailure(): void {
    if (this.recoveryFailureReported || !this.recovering) return;
    this.recoveryFailureReported = true;
    this.status(RECOVERY_FAILURE_STATUS);
  }

  /** Detach the room while keeping the processed microphone track available for rejoin. */
  private releaseRoom(): void {
    for (const id of this.pendingUnsubscriptions.keys()) this.cancelUnsubscription(id);
    this.reportSpeaking(false);
    const room = this.room;
    this.room = null;
    this.localTrack = null;
    room?.removeAllListeners();
    void room?.disconnect(false);
    this.pendingRemoteStreams.clear();
    for (const id of this.peers.keys()) this.clearRemoteStream(id);
  }

  /** Consume the grid's complete listener-specific voice authorization and mix. */
  setVoiceAcoustics(sources: readonly VoiceAcousticSource[], allowedListenerIds: readonly string[]): void {
    this.voiceAcoustics = new Map(sources.map(source => [source.id, source]));
    this.voiceAcousticsReceivedAt = performance.now();
    this.allowedListenerIds = [...allowedListenerIds];
    for (const peer of this.peers.values()) this.applyVoiceAcoustics(peer);
    this.syncPublisherPermissions();
    this.syncSubscriptions();
  }

  private applyVoiceAcoustics(peer: PeerRuntime, interpolate?: () => void): void {
    const source = this.voiceAcoustics.get(peer.id);
    const mix = source ? voiceAcousticMix(source, performance.now() - this.voiceAcousticsReceivedAt, interpolate) : null;
    peer.acousticGain = mix?.gain ?? 0;
    peer.occlusionLowpassHz = mix?.lowpassHz ?? 20_000;
    peer.voicePosition = mix?.position;
  }

  /** Advance server-projected door phases at the audio presentation rate. */
  updateVoiceAcoustics(interpolate: () => void): void {
    for (const peer of this.peers.values()) this.applyVoiceAcoustics(peer, interpolate);
  }

  setPeerNickname(id: string, nickname: string): void {
    const peer = this.peers.get(id);
    if (peer) peer.nickname = nickname;
  }

  setPeerListenGain(id: string, gain: number): void {
    const peer = this.peers.get(id);
    if (peer && peer.listenGain !== gain) {
      peer.listenGain = gain;
      this.audio.requestSpatialUpdate?.();
    }
  }

  getPeerListenGain(id: string): number {
    const peer = this.peers.get(id);
    return peer && Number.isFinite(peer.listenGain) ? Math.max(0, peer.listenGain as number) : 1;
  }

  /** Resolve personal voice mute independently from world subscriptions and volume. */
  setVoiceMuteResolver(resolver: (peer: PeerRuntime) => boolean): void {
    this.voiceMuteResolver = resolver;
    this.refreshVoiceMutes();
  }

  refreshVoiceMutes(): void {
    for (const peer of this.peers.values()) {
      peer.voiceMuted = this.voiceMuteResolver(peer);
      const muteTarget = peer.preferenceGain ?? peer.gain;
      if (peer.voiceMuted && muteTarget) {
        muteTarget.gain.cancelScheduledValues(0);
        muteTarget.gain.value = 0;
      }
    }
  }

  async setOutputDevice(deviceId: string): Promise<void> {
    this.outputDeviceId = deviceId;
    await this.audio.setOutputDevice(deviceId).catch(() => {
      this.status('Could not switch audio output. Check your output device.');
    });
    await this.room?.switchActiveDevice('audiooutput', deviceId).catch(() => undefined);
  }

  suspendRemoteAudio(): void {
    for (const peer of this.peers.values()) this.audio.cleanupPeerAudio(peer);
  }

  async resumeRemoteAudio(): Promise<void> {
    for (const peer of this.peers.values()) {
      const stream = peer.remoteStream;
      if (stream) await this.audio.attachRemoteStream(peer, stream, () => this.canAttach(peer, stream));
    }
  }

  private async publishOutboundTrack(): Promise<void> {
    if (this.room?.state !== ConnectionState.Connected || !this.outboundTrack) return;
    this.syncPublisherPermissions();
    if (this.localTrack) {
      await this.localTrack.replaceTrack(this.outboundTrack, true);
      return;
    }
    this.localTrack = new LocalAudioTrack(this.outboundTrack, undefined, true);
    await this.room.localParticipant.publishTrack(this.localTrack);
  }

  private setRemoteStream(participantId: string, stream: MediaStream): void {
    const peer = this.peers.get(participantId);
    if (peer && !this.shouldSubscribe(peer)) return;
    if (!peer || peer.userId === undefined) {
      this.pendingRemoteStreams.set(participantId, stream);
      return;
    }
    this.attachRemoteStream(peer, stream);
  }

  private attachRemoteStream(peer: PeerRuntime, stream: MediaStream): void {
    this.audio.cleanupPeerAudio(peer);
    peer.remoteStream = stream;
    if (this.audio.isVoiceLayerEnabled()) {
      void this.audio.attachRemoteStream(peer, stream, () => this.canAttach(peer, stream));
    }
  }

  private clearRemoteStream(participantId: string): void {
    this.pendingRemoteStreams.delete(participantId);
    const peer = this.peers.get(participantId);
    if (!peer) return;
    this.audio.cleanupPeerAudio(peer);
    peer.remoteStream = undefined;
  }

  private canAttach(peer: PeerRuntime, stream: MediaStream): boolean {
    return this.peers.get(peer.id) === peer && peer.remoteStream === stream
      && this.audio.isVoiceLayerEnabled() && this.shouldSubscribe(peer);
  }

  private syncSubscriptions(): void {
    for (const participantId of this.peers.keys()) {
      this.syncParticipantSubscription(participantId);
    }
  }

  private syncParticipantSubscription(participantId: string): void {
    const peer = this.peers.get(participantId);
    const participant = this.room?.remoteParticipants.get(participantId);
    if (!peer || !participant) return;
    const subscribed = this.shouldSubscribe(peer);
    if (!subscribed && peer.remoteStream) {
      if (!this.pendingUnsubscriptions.has(participantId)) {
        const timer = setTimeout(() => {
          this.pendingUnsubscriptions.delete(participantId);
          if (this.peers.get(participantId) !== peer || this.shouldSubscribe(peer)) return;
          for (const publication of participant.audioTrackPublications.values()) syncSubscription(publication, false);
          this.clearRemoteStream(participantId);
        }, SPATIAL_RAMP_SECONDS * 1000);
        this.pendingUnsubscriptions.set(participantId, timer);
      }
      return;
    }
    this.cancelUnsubscription(participantId);
    for (const publication of participant.audioTrackPublications.values()) {
      syncSubscription(publication, subscribed);
    }
    if (!subscribed) {
      this.clearRemoteStream(participantId);
    }
  }

  /** Talkers this listener hears through a channel, whose stream it needs too. */
  setChannelTalkers(talkers: ReadonlySet<string>): void {
    if (talkers.size === this.channelTalkers.size && [...talkers].every(id => this.channelTalkers.has(id))) return;
    this.channelTalkers = new Set(talkers);
    this.syncSubscriptions();
  }

  /** Muting releases microphone interruption without waiting for LiveKit detection. */
  setLocalVoiceEnabled(enabled: boolean): void {
    this.localVoiceEnabled = enabled;
    if (!enabled) this.reportSpeaking(false);
  }

  private reportSpeaking(speaking: boolean): void {
    if (this.localSpeaking === speaking) return;
    this.localSpeaking = speaking;
    if (this.speakingTimer !== null) clearInterval(this.speakingTimer);
    this.speakingTimer = null;
    this.speakingReporter(speaking);
    if (speaking) {
      this.speakingTimer = setInterval(() => this.speakingReporter(true), 2_000);
    }
  }

  /** Tell the grid whenever your own voice starts or stops speaking. */
  setSpeakingReporter(report: (speaking: boolean) => void): void {
    this.speakingReporter = report;
  }

  private shouldSubscribe(peer: PeerRuntime): boolean {
    // Someone heard only through a channel still needs their stream; their
    // direct path stays silent because it has no grid source.
    return this.voiceAcoustics.has(peer.id) || this.channelTalkers.has(peer.id);
  }

  private syncPublisherPermissions(): void {
    const ids = [...new Set(this.allowedListenerIds)].sort();
    if (!this.room || (this.appliedPublisherPermissionIds !== null
      && ids.length === this.appliedPublisherPermissionIds.length
      && ids.every((id, index) => id === this.appliedPublisherPermissionIds?.[index]))) return;
    // Typed so a misspelled field fails to compile; LiveKit treats a missing
    // allowAll as no tracks allowed.
    this.room.localParticipant.setTrackSubscriptionPermissions(false, ids.map((id): ParticipantTrackPermission => ({
      participantIdentity: id, allowAll: true,
    })));
    this.appliedPublisherPermissionIds = ids;
  }

  private cancelUnsubscription(participantId: string): void {
    const timer = this.pendingUnsubscriptions.get(participantId);
    if (timer !== undefined) clearTimeout(timer);
    this.pendingUnsubscriptions.delete(participantId);
  }
}
