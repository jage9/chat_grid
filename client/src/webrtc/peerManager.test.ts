import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest';
import { ConnectionState, RoomEvent, Track, type LocalAudioTrack } from 'livekit-client';
import { createSpatialUpdates } from '../audio/spatialUpdates';
import type { AudioEngine } from '../audio/audioEngine';
import { PeerManager } from './peerManager';
import { SPATIAL_RAMP_SECONDS } from '../audio/spatial';
import voiceAcoustics from '../state/fixtures/voiceAcoustics.json';

const livekit = vi.hoisted(() => {
  class MockRoom {
    static instances: MockRoom[] = [];
    handlers = new Map<string, (...args: unknown[]) => void>();
    state = 'disconnected';
    remoteParticipants = new Map<string, unknown>();
    localParticipant = { publishTrack: vi.fn(async (_track: LocalAudioTrack): Promise<void> => undefined), setTrackSubscriptionPermissions: vi.fn() };
    connect = vi.fn(async (_url: string, _token: string) => { this.state = 'connected'; });
    disconnect = vi.fn(async (_stopTracks?: boolean) => {
      this.state = 'disconnected';
      this.emit('disconnected');
    });
    removeAllListeners = vi.fn(() => { this.handlers.clear(); });
    constructor() { MockRoom.instances.push(this); }
    on(event: string, handler: (...args: unknown[]) => void) { this.handlers.set(event, handler); }
    emit(event: string, ...args: unknown[]) { this.handlers.get(event)?.(...args); }
  }
  return { MockRoom };
});

vi.mock('livekit-client', async (importOriginal) => {
  const original = await importOriginal<typeof import('livekit-client')>();
  return {
    ...original,
    Room: livekit.MockRoom,
    LocalAudioTrack: class {
      constructor(public mediaStreamTrack: MediaStreamTrack) {}
      replaceTrack = vi.fn(async (track: MediaStreamTrack) => {
        this.mediaStreamTrack = track;
        return this;
      });
    },
  };
});

function setup() {
  let running = true;
  const status = vi.fn();
  const requestToken = vi.fn();
  const attachRemoteStream = vi.fn(async () => undefined);
  const cleanupPeerAudio = vi.fn();
  const audio = { cleanupPeerAudio, isVoiceLayerEnabled: () => true, attachRemoteStream } as unknown as AudioEngine;
  const manager = new PeerManager(audio, status, {
    isSessionRunning: () => running,
    requestToken,
  });
  manager.setVoiceAcoustics(['speaker', 'new-peer', 'new-session'].map(id => ({ id, gain: 1, lowpassHz: 20_000, barriers: [] })), []);
  return { manager, status, requestToken, attachRemoteStream, cleanupPeerAudio, stopGrid: () => { running = false; } };
}

function audioPublication(desired = false) {
  return {
    kind: Track.Kind.Audio,
    get isDesired() { return desired; },
    setSubscribed: vi.fn((subscribe: boolean) => { desired = subscribe; }),
  };
}

function latestRoom() {
  return livekit.MockRoom.instances[livekit.MockRoom.instances.length - 1];
}

beforeEach(() => {
  vi.useFakeTimers();
  livekit.MockRoom.instances = [];
});
afterEach(() => { vi.useRealTimers(); vi.unstubAllGlobals(); });


describe('voice heard through channels', () => {
  it('subscribes to a talker heard only through a channel, with a silent direct path', async () => {
    const { manager } = setup();
    const peer = manager.ensurePeer('announcer', { userId: 'account', x: 30, y: 30, z: 0 });
    await manager.connectToRoom('wss://voice.test', 'token');
    const publication = audioPublication();
    latestRoom().remoteParticipants.set(peer.id, { identity: peer.id, audioTrackPublications: new Map([['voice', publication]]) });

    manager.setChannelTalkers(new Set(['announcer']));
    expect(publication.setSubscribed).toHaveBeenLastCalledWith(true);
    expect(peer.acousticGain).toBe(0);

    manager.setChannelTalkers(new Set());
    vi.runAllTimers();
    expect(publication.setSubscribed).toHaveBeenLastCalledWith(false);
    manager.cleanupAll();
  });

  it('refreshes active speech and releases interruption on mute and room loss', async () => {
    const { manager } = setup();
    const report = vi.fn();
    manager.setSpeakingReporter(report);
    await manager.connectToRoom('wss://voice.test', 'token');
    const room = latestRoom();
    room.emit(RoomEvent.ActiveSpeakersChanged, [room.localParticipant]);
    await vi.advanceTimersByTimeAsync(2_000);
    expect(report.mock.calls).toEqual([[true], [true]]);
    manager.setLocalVoiceEnabled(false);
    expect(report).toHaveBeenLastCalledWith(false);
    await vi.advanceTimersByTimeAsync(4_000);
    expect(report).toHaveBeenCalledTimes(3);
    manager.setLocalVoiceEnabled(true);
    room.emit(RoomEvent.ActiveSpeakersChanged, [room.localParticipant]);
    room.emit(RoomEvent.Disconnected);
    expect(report).toHaveBeenLastCalledWith(false);
    manager.cleanupAll();
  });

  it('reports only changes in whether your own voice is speaking', async () => {
    const { manager } = setup();
    const report = vi.fn();
    manager.setSpeakingReporter(report);
    await manager.connectToRoom('wss://voice.test', 'token');
    const room = latestRoom();

    room.emit(RoomEvent.ActiveSpeakersChanged, [room.localParticipant]);
    room.emit(RoomEvent.ActiveSpeakersChanged, [room.localParticipant, { identity: 'other' }]);
    room.emit(RoomEvent.ActiveSpeakersChanged, [{ identity: 'other' }]);

    expect(report.mock.calls).toEqual([[true], [false]]);
    manager.cleanupAll();
  });
});

describe('LiveKit voice recovery', () => {
  it('applies the server curtain fixture to playback and subscription authorization', async () => {
    const { manager } = setup();
    manager.setVoiceAcoustics(voiceAcoustics.curtain.sources, voiceAcoustics.curtain.allowedListenerIds);
    const peer = manager.ensurePeer('source', { userId: 'account', x: 0, y: 0, z: 0 });
    const joining = manager.connectToRoom('wss://voice.test', 'token');
    const publication = audioPublication();
    latestRoom().remoteParticipants.set(peer.id, { audioTrackPublications: new Map([['voice', publication]]) });
    await joining;
    expect(publication.setSubscribed).toHaveBeenCalledExactlyOnceWith(true);
    expect(peer.acousticGain).toBe(0.4);
    expect(peer.occlusionLowpassHz).toBe(1800);
    manager.cleanupAll();
  });

  it('requests only changes in eligibility, even before a requested track arrives', async () => {
    const { manager } = setup();
    const peer = manager.ensurePeer('speaker', { userId: 'account' });
    await manager.connectToRoom('wss://voice.test', 'token');
    const room = latestRoom();
    const publication = audioPublication();
    const participant = { identity: peer.id, audioTrackPublications: new Map([['voice', publication]]) };
    room.remoteParticipants.set(peer.id, participant);
    room.emit(RoomEvent.TrackPublished, publication, participant);

    manager.ensurePeer(peer.id, { x: 3, y: 2, z: 1, acousticZoneId: 'cabin' });
    expect(peer).toMatchObject({ x: 3, y: 2, z: 1, acousticZoneId: 'cabin' });
    const sources = [{ id: peer.id, gain: 0.5, lowpassHz: 800, barriers: [] }];
    manager.setVoiceAcoustics(sources, []);
    expect(peer.acousticGain).toBe(0.5);
    expect(publication.setSubscribed).toHaveBeenCalledExactlyOnceWith(true);

    manager.setVoiceAcoustics([], []);
    manager.setVoiceAcoustics([], []);
    manager.setVoiceAcoustics(sources, []);
    expect(publication.setSubscribed.mock.calls).toEqual([[true], [false], [true]]);

    const replacement = audioPublication();
    participant.audioTrackPublications.set('voice', replacement);
    room.emit(RoomEvent.Reconnected);
    expect(replacement.setSubscribed).toHaveBeenCalledExactlyOnceWith(true);
    room.emit(RoomEvent.TrackPublished, replacement, participant);
    expect(replacement.setSubscribed).toHaveBeenCalledExactlyOnceWith(true);
    manager.cleanupAll();
  });

  it('starts with denied subscriptions and installs the publisher allowlist before publishing', async () => {
    const { manager } = setup();
    manager.setVoiceAcoustics([], ['allowed-listener']);
    const track = {} as MediaStreamTrack;
    await manager.replaceOutgoingTrack({ getAudioTracks: () => [track] } as MediaStream);
    await manager.connectToRoom('wss://voice.test', 'token');
    const room = latestRoom();
    const permissions = room.localParticipant.setTrackSubscriptionPermissions;
    expect(permissions.mock.calls).toEqual([
      [false, []],
      [false, [{ participantIdentity: 'allowed-listener', allowAll: true }]],
    ]);
    expect(permissions.mock.invocationCallOrder[1]).toBeLessThan(room.localParticipant.publishTrack.mock.invocationCallOrder[0]);
    expect(room.connect).toHaveBeenCalledWith('wss://voice.test', 'token', { autoSubscribe: false });

    manager.setVoiceAcoustics([], ['allowed-listener']);
    expect(permissions).toHaveBeenCalledTimes(2);
    manager.setVoiceAcoustics([], []);
    expect(permissions).toHaveBeenLastCalledWith(false, []);
    const permissionCallCount = permissions.mock.calls.length;
    room.emit(RoomEvent.Reconnected);
    await vi.advanceTimersByTimeAsync(0);
    expect(permissions).toHaveBeenLastCalledWith(false, []);
    expect(permissions).toHaveBeenCalledTimes(permissionCallCount);
    manager.cleanupAll();
  });

  it('uses server transmission and denies missing sources before attaching a received track', async () => {
    vi.stubGlobal('MediaStream', class { constructor(public tracks: unknown[]) {} });
    const { manager, attachRemoteStream } = setup();
    manager.setVoiceAcoustics([], []);
    const peer = manager.ensurePeer('speaker', { userId: 'account', x: 0, y: 0, z: 0 });
    await manager.connectToRoom('wss://voice.test', 'token');
    const publication = audioPublication(true);
    latestRoom().remoteParticipants.set(peer.id, { audioTrackPublications: new Map([['voice', publication]]) });
    latestRoom().emit(RoomEvent.TrackSubscribed, { kind: Track.Kind.Audio, mediaStreamTrack: {} }, publication, { identity: peer.id });
    expect(publication.setSubscribed).toHaveBeenLastCalledWith(false);
    expect(attachRemoteStream).not.toHaveBeenCalled();
    expect(peer.acousticGain).toBe(0);
    manager.setVoiceAcoustics([{ id: peer.id, gain: 0.7, lowpassHz: 9000, barriers: [] }], []);
    expect(publication.setSubscribed).toHaveBeenLastCalledWith(true);
    expect(peer.acousticGain).toBe(0.7);
    expect(peer.occlusionLowpassHz).toBe(9000);
    manager.setVoiceAcoustics([], []);
    expect(peer.acousticGain).toBe(0);
    manager.cleanupAll();
  });

  it('applies a projection received before presence and clears it when the session ends', async () => {
    const { manager } = setup();
    manager.setVoiceAcoustics([{ id: 'speaker', gain: 0.25, lowpassHz: 800, barriers: [] }], []);
    expect(manager.ensurePeer('speaker', {}).acousticGain).toBe(0.25);
    manager.cleanupAll();
    expect(manager.ensurePeer('speaker', {}).acousticGain).toBe(0);
  });

  it('finishes closing a voice path between grid packets', async () => {
    const { manager } = setup();
    const updates = createSpatialUpdates(() => manager.updateVoiceAcoustics(updates.interpolate));
    const speaker = manager.ensurePeer('speaker', { userId: 'account' });
    manager.setVoiceAcoustics([{ id: speaker.id, gain: 1, lowpassHz: 20_000, barriers: [{
      strength: 0, soundTransmission: .25, occlusionLowpassHz: 800,
      phase: { id: 1, state: 'closing', elapsedMs: 500, durationMs: 1000 },
    }] }], []);
    updates.request();
    expect(speaker.acousticGain).toBe(.625);
    await vi.advanceTimersByTimeAsync(550);
    expect(speaker.acousticGain).toBe(.25);
    expect(speaker.occlusionLowpassHz).toBeCloseTo(800);
    manager.cleanupAll();
  });

  it('keeps the stream through its spatial fade after the server removes the source', async () => {
    const { manager, cleanupPeerAudio } = setup();
    const peer = manager.ensurePeer('speaker', { userId: 'account', x: 0, y: 0, z: 0 });
    await manager.connectToRoom('wss://voice.test', 'token');
    const publication = audioPublication(true);
    latestRoom().remoteParticipants.set(peer.id, { audioTrackPublications: new Map([['voice', publication]]) });
    peer.remoteStream = {} as MediaStream;
    cleanupPeerAudio.mockClear();
    manager.setVoiceAcoustics([], []);
    expect(cleanupPeerAudio).not.toHaveBeenCalled();
    expect(publication.setSubscribed).not.toHaveBeenCalledWith(false);
    await vi.advanceTimersByTimeAsync(SPATIAL_RAMP_SECONDS * 1000 - 1);
    expect(peer.remoteStream).toBeDefined();
    await vi.advanceTimersByTimeAsync(1);
    expect(publication.setSubscribed).toHaveBeenLastCalledWith(false);
    expect(peer.remoteStream).toBeUndefined();
    expect(cleanupPeerAudio).toHaveBeenCalledOnce();
    manager.cleanupAll();
  });

  it('cancels a pending departure when a rider becomes audible again and handles new floor arrivals', async () => {
    const { manager, cleanupPeerAudio } = setup();
    const peer = manager.ensurePeer('speaker', { userId: 'account', x: 0, y: 0, z: 0 });
    await manager.connectToRoom('wss://voice.test', 'token');
    const publication = audioPublication(true);
    latestRoom().remoteParticipants.set(peer.id, { audioTrackPublications: new Map([['voice', publication]]) });
    peer.remoteStream = {} as MediaStream;
    cleanupPeerAudio.mockClear();
    manager.setVoiceAcoustics([], []);
    await vi.advanceTimersByTimeAsync(100);
    manager.setVoiceAcoustics([
      { id: peer.id, gain: 1, lowpassHz: 20_000, barriers: [] },
      { id: 'new-peer', gain: 1, lowpassHz: 20_000, barriers: [] },
    ], []);
    await vi.advanceTimersByTimeAsync(1000);
    expect(publication.setSubscribed).not.toHaveBeenCalled();
    expect(cleanupPeerAudio).not.toHaveBeenCalled();
    const arrival = audioPublication();
    latestRoom().remoteParticipants.set('new-peer', { audioTrackPublications: new Map([['voice', arrival]]) });
    manager.ensurePeer('new-peer', { userId: 'other', x: 0, y: 0, z: 40, acousticZoneId: 'floor:40' });
    expect(arrival.setSubscribed).toHaveBeenLastCalledWith(true);
    manager.removePeer(peer.id);
    await vi.advanceTimersByTimeAsync(1000);
    expect(cleanupPeerAudio).toHaveBeenCalledOnce();
    manager.cleanupAll();
  });

  it('invalidates pending audio attachments after the track or peer disappears', async () => {
    vi.stubGlobal('MediaStream', class { constructor(public tracks: unknown[]) {} });
    const { manager, attachRemoteStream } = setup();
    manager.ensurePeer('speaker', { userId: 'account', x: 0, y: 0, z: 0 });
    await manager.connectToRoom('wss://voice.test', 'token');
    latestRoom().emit(RoomEvent.TrackSubscribed, { kind: Track.Kind.Audio, mediaStreamTrack: {} }, { setSubscribed: vi.fn() }, { identity: 'speaker' });
    const guard = (attachRemoteStream.mock.calls[0] as unknown as [unknown, unknown, () => boolean])[2];
    expect(guard()).toBe(true);
    manager.removePeer('speaker');
    expect(guard()).toBe(false);
    manager.cleanupAll();
  });

  it('uses the server snapshot for subscription eligibility, including a muted source', async () => {
    const { manager } = setup();
    const peer = manager.ensurePeer('speaker', { x: 20, y: 0, z: 0, acousticZoneId: 'cabin-a' });
    const publication = audioPublication();
    await manager.connectToRoom('wss://voice.test', 'token');
    const room = latestRoom();
    room.remoteParticipants.set('speaker', { audioTrackPublications: new Map([['audio', publication]]) });

    manager.setVoiceAcoustics([{ id: peer.id, gain: 0, lowpassHz: 20_000, barriers: [] }], []);
    expect(publication.setSubscribed).toHaveBeenLastCalledWith(true);
    expect(peer.acousticGain).toBe(0);
    manager.setVoiceAcoustics([], []);
    expect(publication.setSubscribed).toHaveBeenLastCalledWith(false);
    manager.cleanupAll();
  });

  it.each([false, true])('waits for signaling identity when voice arrives first (placeholder %s)', async (placeholder) => {
    vi.stubGlobal('MediaStream', class { constructor(public tracks: unknown[]) {} });
    const { manager, attachRemoteStream } = setup();
    manager.setVoiceMuteResolver((peer) => peer.userId === 'muted-account');
    if (placeholder) manager.ensurePeer('new-session', { nickname: 'user...', x: 0, y: 0, z: 0 });
    await manager.connectToRoom('wss://voice.test', 'token');
    latestRoom().emit(
      RoomEvent.TrackSubscribed,
      { kind: Track.Kind.Audio, mediaStreamTrack: {} },
      { setSubscribed: vi.fn() },
      { identity: 'new-session' },
    );
    expect(attachRemoteStream).not.toHaveBeenCalled();
    if (!placeholder) manager.ensurePeer('new-session', { nickname: 'user...' });
    expect(attachRemoteStream).not.toHaveBeenCalled();
    const peer = manager.ensurePeer('new-session', { userId: 'muted-account', x: 0, y: 0, z: 0 });
    expect(peer.voiceMuted).toBe(true);
    expect(attachRemoteStream).toHaveBeenCalledTimes(1);
    expect(attachRemoteStream).toHaveBeenCalledWith(expect.objectContaining({ voiceMuted: true }), expect.anything(), expect.any(Function));
  });

  it('applies mute before a peer can attach audio and retains listen gain through refresh', () => {
    const { manager } = setup();
    let muted = true;
    manager.setVoiceMuteResolver((peer) => muted && peer.userId === 'speaker');
    const peer = manager.ensurePeer('session-1', { userId: 'speaker' });
    expect(peer.voiceMuted).toBe(true);
    manager.setPeerListenGain(peer.id, 0.4);
    const gain = { value: 0.4, cancelScheduledValues: vi.fn() };
    peer.gain = { gain } as unknown as GainNode;
    manager.refreshVoiceMutes();
    expect(gain.value).toBe(0);
    expect(manager.getPeerListenGain(peer.id)).toBe(0.4);
    muted = false;
    manager.refreshVoiceMutes();
    expect(peer.voiceMuted).toBe(false);
    expect(manager.getPeerListenGain(peer.id)).toBe(0.4);
    manager.ensurePeer('session-2', {});
    muted = true;
    expect(manager.ensurePeer('session-2', { userId: 'speaker' }).voiceMuted).toBe(true);
  });

  it('publishes the first microphone captured during an SDK reconnect', async () => {
    const { manager, status } = setup();
    await manager.connectToRoom('wss://voice.test', 'token');
    const room = latestRoom();
    room.state = ConnectionState.Reconnecting;
    room.emit(RoomEvent.Reconnecting);
    const track = { stop: vi.fn() } as unknown as MediaStreamTrack;
    await manager.replaceOutgoingTrack({ getAudioTracks: () => [track] } as MediaStream);
    expect(room.localParticipant.publishTrack).not.toHaveBeenCalled();

    room.state = ConnectionState.Connected;
    room.emit(RoomEvent.Reconnected);
    await vi.advanceTimersByTimeAsync(0);

    expect(room.localParticipant.publishTrack).toHaveBeenCalledTimes(1);
    expect(room.localParticipant.publishTrack).toHaveBeenCalledWith(
      expect.objectContaining({ mediaStreamTrack: track }),
    );
    expect(status).toHaveBeenLastCalledWith('Voice reconnected.');
    manager.cleanupAll();
  });

  it('applies only the latest microphone replacement after an SDK reconnect', async () => {
    const { manager } = setup();
    const originalTrack = { stop: vi.fn() } as unknown as MediaStreamTrack;
    await manager.replaceOutgoingTrack({ getAudioTracks: () => [originalTrack] } as MediaStream);
    await manager.connectToRoom('wss://voice.test', 'token');
    const room = latestRoom();
    const publishedTrack = room.localParticipant.publishTrack.mock.calls[0][0];
    room.state = ConnectionState.Reconnecting;
    room.emit(RoomEvent.Reconnecting);
    const replacedTrack = { stop: vi.fn() } as unknown as MediaStreamTrack;
    const latestTrack = { stop: vi.fn() } as unknown as MediaStreamTrack;
    await manager.replaceOutgoingTrack({ getAudioTracks: () => [replacedTrack] } as MediaStream);
    await manager.replaceOutgoingTrack({ getAudioTracks: () => [latestTrack] } as MediaStream);
    expect(publishedTrack.mediaStreamTrack).toBe(originalTrack);

    room.state = ConnectionState.Connected;
    room.emit(RoomEvent.Reconnected);
    await vi.advanceTimersByTimeAsync(0);

    expect(publishedTrack.mediaStreamTrack).toBe(latestTrack);
    expect(room.localParticipant.publishTrack).toHaveBeenCalledTimes(1);
    manager.cleanupAll();
  });

  it('requests fresh credentials if microphone publication fails after an SDK reconnect', async () => {
    const { manager, status, requestToken } = setup();
    await manager.connectToRoom('wss://voice.test', 'token');
    const room = latestRoom();
    room.state = ConnectionState.Reconnecting;
    const track = { stop: vi.fn() } as unknown as MediaStreamTrack;
    await manager.replaceOutgoingTrack({ getAudioTracks: () => [track] } as MediaStream);
    room.localParticipant.publishTrack.mockRejectedValueOnce(new Error('publication failed'));

    room.state = ConnectionState.Connected;
    room.emit(RoomEvent.Reconnected);
    await vi.advanceTimersByTimeAsync(2000);

    expect(status).not.toHaveBeenCalledWith('Voice reconnected.');
    expect(room.disconnect).toHaveBeenCalledWith(false);
    expect(requestToken).toHaveBeenCalledTimes(1);
    await manager.connectToRoom('wss://voice.test', 'fresh-token');
    expect(latestRoom().localParticipant.publishTrack).toHaveBeenCalledWith(
      expect.objectContaining({ mediaStreamTrack: track }),
    );
    expect(status).toHaveBeenLastCalledWith('Voice reconnected.');
    manager.cleanupAll();
  });

  it.each([
    ['cleanup', 'success'],
    ['cleanup', 'failure'],
    ['room replacement', 'success'],
    ['room replacement', 'failure'],
  ])('ignores publication after %s followed by %s during SDK recovery', async (action, outcome) => {
    const { manager, status, requestToken } = setup();
    await manager.connectToRoom('wss://voice.test', 'token');
    const room = latestRoom();
    room.state = ConnectionState.Reconnecting;
    const track = { stop: vi.fn() } as unknown as MediaStreamTrack;
    await manager.replaceOutgoingTrack({ getAudioTracks: () => [track] } as MediaStream);
    let finishPublication = () => {};
    room.localParticipant.publishTrack.mockImplementationOnce(() => new Promise<void>((resolve, reject) => {
      finishPublication = () => outcome === 'success' ? resolve() : reject(new Error('room closed'));
    }));

    room.state = ConnectionState.Connected;
    room.emit(RoomEvent.Reconnected);
    expect(status).not.toHaveBeenCalledWith('Voice reconnected.');
    if (action === 'cleanup') manager.cleanupAll();
    else await manager.connectToRoom('wss://voice.test', 'replacement-token');
    finishPublication();
    await vi.advanceTimersByTimeAsync(60000);

    expect(status).not.toHaveBeenCalled();
    expect(requestToken).not.toHaveBeenCalled();
    expect(livekit.MockRoom.instances).toHaveLength(action === 'cleanup' ? 1 : 2);
    if (action === 'room replacement') expect(latestRoom().state).toBe(ConnectionState.Connected);
    manager.cleanupAll();
  });

  it('requests at most three fresh credentials when no token response arrives', async () => {
    const { manager, status, requestToken } = setup();
    await manager.connectToRoom('wss://voice.test', 'old-token');
    const room = latestRoom();
    room.emit(RoomEvent.Disconnected);
    room.emit(RoomEvent.Disconnected);
    expect(status).toHaveBeenCalledWith('Voice reconnecting...');
    expect(requestToken).not.toHaveBeenCalled();
    for (const [index, delay] of [2000, 4000, 8000].entries()) {
      await vi.advanceTimersByTimeAsync(delay - 1);
      expect(requestToken).toHaveBeenCalledTimes(index);
      await vi.advanceTimersByTimeAsync(1);
      expect(requestToken).toHaveBeenCalledTimes(index + 1);
    }
    await vi.advanceTimersByTimeAsync(8000 - 1);
    expect(status).not.toHaveBeenCalledWith('Voice unavailable. Disconnect and connect to retry.');
    await vi.advanceTimersByTimeAsync(1);
    expect(status).toHaveBeenLastCalledWith('Voice unavailable. Disconnect and connect to retry.');
    await vi.advanceTimersByTimeAsync(60000);
    expect(requestToken).toHaveBeenCalledTimes(3);
    expect(room.connect).toHaveBeenCalledTimes(1);
    expect(livekit.MockRoom.instances).toHaveLength(1);
    manager.cleanupAll();
  });

  it('cancels token retries and republishes the existing outbound track on a fresh join', async () => {
    const { manager, status, requestToken } = setup();
    const track = { stop: vi.fn() } as unknown as MediaStreamTrack;
    await manager.replaceOutgoingTrack({ getAudioTracks: () => [track] } as MediaStream);
    const peer = manager.ensurePeer('peer', { nickname: 'Other user' });
    await manager.connectToRoom('wss://voice.test', 'old-token');
    latestRoom().emit(RoomEvent.Disconnected);
    await vi.advanceTimersByTimeAsync(2000);
    await manager.connectToRoom('wss://voice.test', 'fresh-token');
    const room = latestRoom();
    expect(room.connect).toHaveBeenCalledWith('wss://voice.test', 'fresh-token', { autoSubscribe: false });
    expect(room.localParticipant.publishTrack).toHaveBeenCalledWith(expect.objectContaining({ mediaStreamTrack: track }));
    expect(manager.ensurePeer('peer', {})).toBe(peer);
    expect(status).toHaveBeenLastCalledWith('Voice reconnected.');
    await vi.advanceTimersByTimeAsync(60000);
    expect(requestToken).toHaveBeenCalledTimes(1);
    expect(track.stop).not.toHaveBeenCalled();
    manager.cleanupAll();
  });

  it('does not recover during intentional room replacement or cleanup', async () => {
    const { manager, status, requestToken } = setup();
    await manager.connectToRoom('wss://voice.test', 'first-token');
    const oldRoom = latestRoom();
    await manager.connectToRoom('wss://voice.test', 'second-token');
    expect(oldRoom.disconnect).toHaveBeenCalledWith(false);
    manager.cleanupAll();
    oldRoom.emit(RoomEvent.Disconnected);
    await vi.advanceTimersByTimeAsync(60000);
    expect(requestToken).not.toHaveBeenCalled();
    expect(status).not.toHaveBeenCalled();
  });

  it.each(['cleanup', 'grid stopped'])('stops pending retries after %s', async (action) => {
    const { manager, requestToken, stopGrid } = setup();
    await manager.connectToRoom('wss://voice.test', 'token');
    latestRoom().emit(RoomEvent.Disconnected);
    if (action === 'cleanup') manager.cleanupAll();
    else stopGrid();
    await vi.advanceTimersByTimeAsync(60000);
    expect(requestToken).not.toHaveBeenCalled();
    manager.cleanupAll();
  });

  it('caps fresh-token retries when every join fails', async () => {
    const { manager, status, requestToken } = setup();
    await manager.connectToRoom('wss://voice.test', 'old-token');
    latestRoom().emit(RoomEvent.Disconnected);
    const originalConnect = livekit.MockRoom.prototype.on;
    const on = vi.spyOn(livekit.MockRoom.prototype, 'on').mockImplementation(function (this: InstanceType<typeof livekit.MockRoom>, event, handler) {
      this.connect.mockRejectedValue(new Error('voice unavailable'));
      return originalConnect.call(this, event, handler);
    });
    for (const [index, delay] of [2000, 4000, 8000].entries()) {
      await vi.advanceTimersByTimeAsync(delay);
      expect(requestToken).toHaveBeenCalledTimes(index + 1);
      await expect(manager.connectToRoom('wss://voice.test', `fresh-token-${index + 1}`)).rejects.toThrow('voice unavailable');
    }
    on.mockRestore();
    await vi.advanceTimersByTimeAsync(60000);
    expect(requestToken).toHaveBeenCalledTimes(3);
    expect(status).toHaveBeenLastCalledWith('Voice unavailable. Disconnect and connect to retry.');
    expect(status).not.toHaveBeenCalledWith('Voice reconnected.');
    manager.cleanupAll();
  });

  it('resets the recovery budget after a successful rejoin', async () => {
    const { manager, requestToken } = setup();
    await manager.connectToRoom('wss://voice.test', 'old-token');
    latestRoom().emit(RoomEvent.Disconnected);
    await vi.advanceTimersByTimeAsync(2000);
    expect(requestToken).toHaveBeenCalledTimes(1);
    await manager.connectToRoom('wss://voice.test', 'fresh-token');

    latestRoom().emit(RoomEvent.Disconnected);
    await vi.advanceTimersByTimeAsync(2000);
    expect(requestToken).toHaveBeenCalledTimes(2);
    manager.cleanupAll();
  });

  it('does not revive a pending join after cleanup', async () => {
    const { manager, status, requestToken } = setup();
    let finishConnect = () => {};
    const originalOn = livekit.MockRoom.prototype.on;
    const on = vi.spyOn(livekit.MockRoom.prototype, 'on').mockImplementation(function (this: InstanceType<typeof livekit.MockRoom>, event, handler) {
      this.connect.mockImplementation(() => new Promise<void>((resolve) => { finishConnect = resolve; }));
      return originalOn.call(this, event, handler);
    });
    const connecting = manager.connectToRoom('wss://voice.test', 'token');
    const room = latestRoom();
    manager.cleanupAll();
    room.state = ConnectionState.Connected;
    finishConnect();
    expect(await connecting).toBe(false);
    expect(room.state).toBe(ConnectionState.Disconnected);
    on.mockRestore();
    expect(room.localParticipant.publishTrack).not.toHaveBeenCalled();
    expect(status).not.toHaveBeenCalled();
    await vi.advanceTimersByTimeAsync(60000);
    expect(requestToken).not.toHaveBeenCalled();
  });
});
