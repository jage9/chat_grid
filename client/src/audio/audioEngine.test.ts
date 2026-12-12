import { afterEach, describe, expect, it, vi } from 'vitest';
import { PeerManager } from '../webrtc/peerManager';
import { incomingMessageSchema, voiceAcousticsSchema, worldAcousticsSchema } from '../network/protocol';
import { createSourceRenderer } from './sourceRenderer';
import { WorldAcousticStore } from './worldAcoustics';
import { AudioEngine, type SpatialPeerRuntime } from './audioEngine';
import { createSpatialPanner, resolveSpatialMix, updateSpatialPanner } from './spatial';

class FakeAudioContext {
  state = 'running';
  destination = {};
  currentTime = 0;
  listener = {
    forwardX: { setTargetAtTime: vi.fn() },
    forwardY: { setTargetAtTime: vi.fn() },
    forwardZ: { setTargetAtTime: vi.fn() },
    upX: { value: 0 }, upY: { value: 1 }, upZ: { value: 0 },
  };
  createPanner() {
    const set = function (this: { value: number }, value: number) { this.value = value; };
    const param = () => ({ value: 0, setTargetAtTime: vi.fn(set), setValueAtTime: vi.fn(set), cancelScheduledValues: vi.fn() });
    return { context: this, positionX: param(), positionY: param(), positionZ: param(), connect: vi.fn(), disconnect: vi.fn() };
  }
  setSinkId = vi.fn(async (_id: string) => undefined);
  createBiquadFilter() { return { type: 'lowpass', frequency: { value: 20_000, setTargetAtTime: vi.fn() }, connect: vi.fn(node => node), disconnect: vi.fn() }; }
  createGain() {
    const param = () => ({
      value: 1,
      setTargetAtTime: vi.fn(function (this: { value: number }, value: number) { this.value = value; }),
      setValueAtTime: vi.fn(function (this: { value: number }, value: number) { this.value = value; }),
      cancelScheduledValues: vi.fn(),
      exponentialRampToValueAtTime: vi.fn(),
      linearRampToValueAtTime: vi.fn(function (this: { value: number }, value: number) { this.value = value; }),
    });
    return { gain: param(), connect: vi.fn(node => node), disconnect: vi.fn() };
  }
}

afterEach(() => vi.unstubAllGlobals());

it('preloads short samples after audio setup and reuses the decoded buffer for a step', async () => {
  const step = '/sounds/steps/default/step-1.ogg';
  const fetchSample = vi.fn(async () => ({ ok: true, arrayBuffer: async () => new ArrayBuffer(1) }));
  const start = vi.fn();
  class SampleContext extends FakeAudioContext {
    decodeAudioData = vi.fn(async () => ({ duration: 0.4 }));
    createBufferSource() { return { buffer: null, connect: vi.fn(node => node), start }; }
  }
  vi.stubGlobal('window', { AudioContext: SampleContext });
  vi.stubGlobal('fetch', fetchSample);
  const audio = new AudioEngine();
  await audio.preloadSamples([step]);
  expect(audio.context).toBe(null);
  expect(fetchSample).not.toHaveBeenCalled();
  await audio.ensureContext();
  await audio.preloadSamples([step, step]);
  await audio.playSample(step);
  expect(fetchSample).toHaveBeenCalledExactlyOnceWith(step);
  expect(start).toHaveBeenCalledOnce();
});

it('places a voice above and east of a listener in the same cell and clears each fractional pose on landing', async () => {
  vi.stubGlobal('window', { AudioContext: FakeAudioContext });
  const audio = new AudioEngine();
  audio.setSpatialMode('hrtf');
  await audio.ensureContext();
  const cell = { x: 5, y: 10, z: 0, acousticZoneId: 'floor:0' };
  const manager = new PeerManager(audio, vi.fn(), { isSessionRunning: () => true, requestToken: vi.fn() });
  const peer = manager.ensurePeer('speaker', cell);
  Object.assign(peer, createSourceRenderer(audio.context!, audio.context!.destination));
  const store = new WorldAcousticStore();
  const listener = { type: 'world_acoustics', reset: false, upserts: [], removedIds: [] };
  store.apply(worldAcousticsSchema.parse({ ...listener, listenerContext: { position: { x: 5.5, y: 10, z: 0.5 } } }));
  const source = { id: 'speaker', gain: 1, lowpassHz: 20000, barriers: [] };
  const sourcePosition = { x: 5.7, y: 10, z: 0.7 };
  const render = (position?: typeof sourcePosition) => {
    const packet = voiceAcousticsSchema.parse({ type: 'voice_acoustics', allowedListenerIds: [], sources: [{ ...source, position }] });
    manager.setVoiceAcoustics(packet.sources, packet.allowedListenerIds);
    audio.updateSpatialAudio(manager.getPeers(), store.listenerAt(cell));
    return [peer.panner!.positionX.value, peer.panner!.positionY.value];
  };
  expect(render(sourcePosition)).toEqual([expect.closeTo(0.2), expect.closeTo(0.2)]);
  expect(render()).toEqual([-0.5, -0.5]);
  store.apply(worldAcousticsSchema.parse({ ...listener, listenerContext: {} }));
  expect(render()).toEqual([0, 0]);
  expect(peer.x).toBe(5);
  expect(cell.x).toBe(5);
});

it('decodes fractional sound origins without relaxing movement cells', () => {
  const point = { x: 5.5, y: 10, z: 0.5, acousticZoneId: 'floor:0' };
  for (const event of [
    { type: 'world_sound', sound: 'step' },
    { type: 'item_use_sound', itemId: 'clock', sound: 'tone' },
    { type: 'item_clock_announce', itemId: 'clock', sounds: ['tone'] },
  ]) expect(incomingMessageSchema.parse({ ...event, ...point })).toMatchObject(point);
  expect(incomingMessageSchema.safeParse({ type: 'update_position', id: 'peer', facingDeg: 0, ...point }).success).toBe(false);
});

describe('tile discovery cues', () => {
  it('plays one common navigation tone west, east and center after the item cue', async () => {
    const scheduleFrequency = vi.fn();
    const positions: { value: number }[] = [];
    class CueContext extends FakeAudioContext {
      createPanner() {
        const panner = super.createPanner();
        positions.push(panner.positionX);
        return panner;
      }
      createOscillator() {
        return { frequency: { setValueAtTime: scheduleFrequency }, connect: vi.fn(), disconnect: vi.fn(), start: vi.fn(), stop: vi.fn() };
      }
    }
    vi.stubGlobal('window', { AudioContext: CueContext });
    const audio = new AudioEngine();
    await audio.ensureContext();
    audio.sfxTileDiscoveryPing(false, []);
    expect(scheduleFrequency).not.toHaveBeenCalled();
    audio.sfxTileDiscoveryPing(true, [-1, 1, 0].map(dx => ({ dx, dy: 0, dz: 0 })));
    expect(scheduleFrequency.mock.calls).toEqual([[1320, 0], [1760, 0.12], [1760, 0.24], [1760, 0.36]]);
    expect(positions.map(position => position.value)).toEqual([-1, 1, 0]);
  });
});

describe('AudioEngine output device', () => {
  it.each(['subscription ended', 'audio suspended'])('abandons pending remote playback after %s', async (reason) => {
    vi.stubGlobal('window', { AudioContext: FakeAudioContext });
    let finishPlay = () => {};
    const pause = vi.fn();
    const element = { srcObject: null as MediaStream | null, muted: false, pause, play: vi.fn(() => new Promise<void>((resolve) => { finishPlay = resolve; })) };
    vi.stubGlobal('Audio', class { constructor() { return element; } });
    const appendChild = vi.fn();
    vi.stubGlobal('document', { body: { appendChild } });
    const audio = new AudioEngine();
    await audio.ensureContext();
    const peer: SpatialPeerRuntime = { nickname: 'Rider', x: 0, y: 0, z: 0 };
    let attached = true;
    const pending = audio.attachRemoteStream(peer, {} as MediaStream, () => attached);
    await Promise.resolve();
    expect(element.play).toHaveBeenCalledOnce();
    if (reason === 'subscription ended') attached = false;
    else {
      audio.cleanupPeerAudio(peer);
      expect(pause).toHaveBeenCalledOnce();
      expect(element.srcObject).toBeNull();
    }
    finishPlay();
    await pending;
    expect(pause).toHaveBeenCalledOnce();
    expect(element.srcObject).toBeNull();
    expect(appendChild).not.toHaveBeenCalled();
    expect(peer.gain).toBeUndefined();
  });

  it('routes an existing context to the selected device and back to default', async () => {
    vi.stubGlobal('window', { AudioContext: FakeAudioContext });
    const audio = new AudioEngine();
    await audio.ensureContext();
    const context = audio.context as unknown as FakeAudioContext;

    await audio.setOutputDevice('speakers');
    expect(context.setSinkId).toHaveBeenLastCalledWith('speakers');
    await audio.setOutputDevice('');
    expect(context.setSinkId).toHaveBeenLastCalledWith('');
  });

  it('keeps UI output outside the shared world transition gain', async () => {
    vi.stubGlobal('window', { AudioContext: FakeAudioContext });
    const audio = new AudioEngine();
    await audio.ensureContext();

    const worldOutput = audio.getOutputDestinationNode() as unknown as {
      gain: {
        value: number;
        cancelScheduledValues: ReturnType<typeof vi.fn>;
        linearRampToValueAtTime: ReturnType<typeof vi.fn>;
      };
    };
    const uiOutput = audio.getUiOutputDestinationNode();
    audio.setWorldTransitionGain(0, 500);

    expect(worldOutput).not.toBe(uiOutput);
    expect(worldOutput.gain.cancelScheduledValues).toHaveBeenCalledWith(0);
    expect(worldOutput.gain.linearRampToValueAtTime).toHaveBeenCalledWith(0, 0.5);
    expect(worldOutput.gain.value).toBe(0);
  });

  it('routes media auditions through the selected device and releases their element', async () => {
    const media = { connect: vi.fn(), disconnect: vi.fn() };
    const element = { pause: vi.fn(), removeAttribute: vi.fn(), load: vi.fn() };
    class PreviewContext extends FakeAudioContext {
      createMediaElementSource = vi.fn(() => media);
    }
    vi.stubGlobal('window', { AudioContext: PreviewContext });
    vi.stubGlobal('Audio', class { constructor() { return element; } });
    const audio = new AudioEngine();
    await audio.setOutputDevice('headset');
    const adapter = await audio.createUiMedia('/preview.ogg', { preload: 'metadata' });
    expect((audio.context as unknown as PreviewContext).setSinkId).toHaveBeenCalledWith('headset');
    expect(media.connect).toHaveBeenCalledExactlyOnceWith(audio.getUiOutputDestinationNode());
    expect(media.connect).not.toHaveBeenCalledWith(audio.getOutputDestinationNode());
    adapter?.dispose();
    expect(element.removeAttribute).toHaveBeenCalledOnce();
    expect(media.disconnect).toHaveBeenCalledOnce();
    const cancelled = new AbortController();
    cancelled.abort();
    expect(await audio.createUiMedia('/closed-picker.ogg', { signal: cancelled.signal })).toBeNull();
    expect((audio.context as unknown as PreviewContext).createMediaElementSource).toHaveBeenCalledOnce();
  });

  it('plays a media audition at the gain it is given and releases its gain node', async () => {
    const media = { connect: vi.fn(), disconnect: vi.fn() };
    const element = { pause: vi.fn(), removeAttribute: vi.fn(), load: vi.fn() };
    class PreviewContext extends FakeAudioContext {
      createMediaElementSource = vi.fn(() => media);
    }
    vi.stubGlobal('window', { AudioContext: PreviewContext });
    vi.stubGlobal('Audio', class { constructor() { return element; } });
    const audio = new AudioEngine();
    for (const gain of [0.4, 0]) {
      const adapter = await audio.createUiMedia('/preview.ogg', { gain });
      const level = media.connect.mock.lastCall![0] as { gain: { value: number }; connect: ReturnType<typeof vi.fn>; disconnect: ReturnType<typeof vi.fn> };
      expect(level.gain.value).toBe(gain);
      expect(level.connect).toHaveBeenCalledWith(audio.getUiOutputDestinationNode());
      adapter?.dispose();
      expect(level.disconnect).toHaveBeenCalledOnce();
    }
  });

  it('starts the destination fade from silence even if an inactive bus reports stale gain', async () => {
    vi.stubGlobal('window', { AudioContext: FakeAudioContext });
    const audio = new AudioEngine();
    await audio.ensureContext();
    const context = audio.context as unknown as FakeAudioContext;
    const output = audio.getOutputDestinationNode() as GainNode;
    audio.setWorldTransitionGain(0, 1000);
    context.currentTime = 1;
    output.gain.value = 0.8;
    audio.setWorldTransitionGain(0, 0);
    output.gain.value = 0.8;
    audio.setWorldTransitionGain(1, 1000);
    expect(output.gain.setValueAtTime).toHaveBeenLastCalledWith(0, 1);
    expect(output.gain.linearRampToValueAtTime).toHaveBeenLastCalledWith(1, 2);
  });

  it.each(['headset', ''])('stores selection %j without creating a context, then applies it on creation', async (deviceId) => {
    vi.stubGlobal('window', { AudioContext: FakeAudioContext });
    const audio = new AudioEngine();
    await audio.setOutputDevice('old-speakers');
    await audio.setOutputDevice(deviceId);
    expect(audio.context).toBeNull();

    await audio.ensureContext();
    const context = audio.context as unknown as FakeAudioContext;
    expect(context.setSinkId).toHaveBeenCalledWith(deviceId);
    await audio.ensureContext();
    expect(context.setSinkId).toHaveBeenCalledTimes(1);
  });

  it('keeps context setup usable if a saved speaker is unavailable', async () => {
    class UnavailableSinkAudioContext extends FakeAudioContext {
      setSinkId = vi.fn(async (_id: string) => { throw new Error('Device unavailable'); });
    }
    vi.stubGlobal('window', { AudioContext: UnavailableSinkAudioContext });
    const audio = new AudioEngine();
    await audio.setOutputDevice('unplugged-speakers');
    await expect(audio.ensureContext()).resolves.toBeUndefined();
    expect(audio.getOutputDestinationNode()).not.toBeNull();
  });

  it('works without browser support for context sink selection', async () => {
    class UnsupportedAudioContext {
      state = 'running';
      destination = {};
      createGain = FakeAudioContext.prototype.createGain;
    }
    vi.stubGlobal('window', { AudioContext: UnsupportedAudioContext });
    const audio = new AudioEngine();
    await audio.setOutputDevice('headset');
    await expect(audio.ensureContext()).resolves.toBeUndefined();
    await expect(audio.setOutputDevice('')).resolves.toBeUndefined();
  });
});

describe('AudioEngine spatial preferences', () => {
  it('gates only muted voice and restores the current listen volume on unmute', async () => {
    vi.stubGlobal('window', { AudioContext: FakeAudioContext });
    const audio = new AudioEngine();
    await audio.ensureContext();
    const makePeer = (voiceMuted: boolean): SpatialPeerRuntime => ({
      nickname: 'speaker', x: 0, y: 0, z: 0, listenGain: 0.75, acousticGain: 1, voiceMuted,
      gain: audio.context!.createGain(),
    });
    const muted = makePeer(true);
    const audible = makePeer(false);
    const listener = { x: 0, y: 0, z: 0 };
    audio.updateSpatialAudio([muted, audible], listener);
    expect(muted.gain!.gain.value).toBe(0);
    expect(audible.gain!.gain.value).toBeGreaterThan(0);
    muted.listenGain = 0.5;
    audio.updateSpatialAudio([muted], listener);
    expect(muted.gain!.gain.value).toBe(0);
    muted.voiceMuted = false;
    audio.updateSpatialAudio([muted], listener);
    expect(muted.gain!.gain.value).toBeCloseTo(audible.gain!.gain.value * 0.5 / 0.75);
    expect(muted.listenGain).toBe(0.5);
  });

  it('remembers standard-mode turns without rotating audio, then applies them in HRTF', async () => {
    vi.stubGlobal('window', { AudioContext: FakeAudioContext });
    const audio = new AudioEngine();
    await audio.ensureContext();
    const context = audio.context as unknown as FakeAudioContext;
    const panner = createSpatialPanner(audio.context!);
    updateSpatialPanner(panner, resolveSpatialMix({ dx: 5, dy: 0, range: 15 }));

    audio.setListenerFacing(90);
    expect(panner.positionX.value).toBeCloseTo(Math.sin(Math.PI / 4));
    expect(panner.positionZ.value).toBeCloseTo(-Math.cos(Math.PI / 4));
    audio.setSpatialMode('hrtf');
    expect(panner.positionX.value).toBeCloseTo(0);
    expect(panner.positionZ.value).toBeCloseTo(-5);
    audio.setSpatialMode('standard');
    expect(panner.positionX.value).toBeCloseTo(Math.sin(Math.PI / 4));
    expect(panner.positionZ.value).toBeCloseTo(-Math.cos(Math.PI / 4));
    audio.setListenerFacing(225);
    expect(panner.positionX.value).toBeCloseTo(Math.sin(Math.PI / 4));
    expect(panner.positionZ.value).toBeCloseTo(-Math.cos(Math.PI / 4));
    audio.setSpatialMode('hrtf');
    expect(panner.positionX.value).toBeCloseTo(-5 / Math.sqrt(2));
    expect(panner.positionZ.value).toBeCloseTo(5 / Math.sqrt(2));
    expect(context.listener.forwardX.setTargetAtTime).not.toHaveBeenCalled();
  });

  it('loads saved HRTF and keeps accepting facing changes with a method-only listener', async () => {
    const setOrientation = vi.fn();
    class MethodOnlyAudioContext extends FakeAudioContext {
      constructor() {
        super();
        Object.defineProperty(this, 'listener', { value: { setOrientation } });
      }
    }
    vi.stubGlobal('window', { AudioContext: MethodOnlyAudioContext });
    const audio = new AudioEngine();
    audio.setSpatialMode('hrtf');
    await expect(audio.ensureContext()).resolves.toBeUndefined();
    expect(audio.getOutputDestinationNode()).not.toBeNull();

    for (const heading of [90, 180, 270, 0, 45]) {
      expect(() => audio.setListenerFacing(heading)).not.toThrow();
    }
    expect(() => audio.setSpatialMode('standard')).not.toThrow();
    expect(() => audio.setSpatialMode('hrtf')).not.toThrow();
    expect(audio.getSpatialMode()).toBe('hrtf');
    expect(setOrientation).not.toHaveBeenCalled();
  });

  it('applies settings chosen before context creation and retains HRTF through mono', async () => {
    vi.stubGlobal('window', { AudioContext: FakeAudioContext });
    const audio = new AudioEngine();
    audio.setSpatialMode('hrtf');
    audio.setListenerFacing(90);
    audio.setOutputMode('mono');
    expect(audio.context).toBeNull();
    await audio.ensureContext();
    const context = audio.context as unknown as FakeAudioContext;
    expect(context.listener.forwardX.setTargetAtTime).not.toHaveBeenCalled();
    expect(audio.toggleOutputMode()).toBe('stereo');
    expect(audio.getSpatialMode()).toBe('hrtf');
  });

  it('keeps wall gain and filtering consistent across standard and HRTF voice updates', async () => {
    vi.stubGlobal('window', { AudioContext: FakeAudioContext });
    const audio = new AudioEngine();
    await audio.ensureContext();

    const gainTarget = vi.fn(function (this: { value: number }, value: number) {
      this.value = value;
    });
    const filterTarget = vi.fn(function (this: { value: number }, value: number) {
      this.value = value;
    });
    const peer = {
      nickname: 'behind-wall',
      x: 4,
      y: 0,
      z: 0,
      acousticGain: 0.35,
      occlusionLowpassHz: 900,
      gain: { gain: { value: 1, setTargetAtTime: gainTarget } },
      occlusionFilter: { frequency: { value: 20_000, setTargetAtTime: filterTarget } },
      panner: createSpatialPanner(audio.context!),
    } as unknown as SpatialPeerRuntime;
    const listener = { x: 0, y: 0, z: 0 };

    audio.setSpatialMode('standard');
    audio.setListenerFacing(90);
    audio.updateSpatialAudio([peer], listener);
    const standardGain = gainTarget.mock.calls[gainTarget.mock.calls.length - 1]?.[0];
    const standardFilter = filterTarget.mock.calls[filterTarget.mock.calls.length - 1]?.[0];
    expect(standardGain).toBeGreaterThan(0);
    expect(standardFilter).toBe(900);
    expect(peer.panner?.panningModel).toBe('equalpower');
    expect(peer.panner?.positionX.value).toBeCloseTo(Math.sin(Math.sin(Math.PI / 10) * Math.PI / 2));
    expect(peer.panner?.positionY.value).toBe(0);
    expect(peer.panner?.positionZ.value).toBeCloseTo(-Math.cos(Math.sin(Math.PI / 10) * Math.PI / 2));

    audio.setSpatialMode('hrtf');
    audio.setListenerFacing(90);
    audio.updateSpatialAudio([peer], listener);
    expect(gainTarget.mock.calls[gainTarget.mock.calls.length - 1]?.[0]).toBeCloseTo(standardGain as number);
    expect(filterTarget.mock.calls[filterTarget.mock.calls.length - 1]?.[0]).toBe(standardFilter);
    expect(peer.panner?.panningModel).toBe('HRTF');
    expect(peer.panner?.positionX.value).toBeCloseTo(0);
    expect(peer.panner?.positionZ.value).toBeCloseTo(-4);

    peer.z = 4;
    audio.updateSpatialAudio([peer], listener);
    const verticalGain = gainTarget.mock.calls[gainTarget.mock.calls.length - 1]?.[0] as number;
    expect(verticalGain).toBeLessThan(standardGain as number);
    expect(verticalGain).toBeGreaterThan(0);
    expect(peer.panner?.positionY.value).toBeCloseTo(4);
    expect(peer.panner?.positionZ.value).toBeCloseTo(-4);

    peer.acousticGain = undefined;
    audio.updateSpatialAudio([peer], listener);
    expect(gainTarget.mock.calls[gainTarget.mock.calls.length - 1]?.[0]).toBeGreaterThan(verticalGain);

    peer.acousticGain = 0;
    peer.occlusionLowpassHz = 120;
    audio.updateSpatialAudio([peer], listener);
    expect(gainTarget.mock.calls[gainTarget.mock.calls.length - 1]?.[0]).toBe(0);
    expect(filterTarget.mock.calls[filterTarget.mock.calls.length - 1]?.[0]).toBe(120);

    audio.setSpatialMode('standard');
    audio.updateSpatialAudio([peer], listener);
    expect(gainTarget.mock.calls[gainTarget.mock.calls.length - 1]?.[0]).toBe(0);
    expect(filterTarget.mock.calls[filterTarget.mock.calls.length - 1]?.[0]).toBe(120);
    expect(peer.panner?.positionX.value).toBe(0);
    expect(peer.panner?.positionY.value).toBe(0);
    expect(peer.panner?.positionZ.value).toBe(-1);
  });
});
