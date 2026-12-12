import initialEvent from '../state/fixtures/transientAcoustics.json';
import { expect, it, vi } from 'vitest';
import { AudioEngine } from './audioEngine';
import { WorldAcousticStore } from './worldAcoustics';
import { PeerTravelatorAudio } from './peerTravelatorAudio';
import { WorldAudioRouter } from './worldAudio';
import { sourceRegistry } from './sourceRegistry';
import { itemClockAnnounceSchema, worldSoundSchema } from '../network/protocol';

function setup() {
  const parameter = () => ({ value: 0, setValueAtTime: vi.fn(), setTargetAtTime: vi.fn(), cancelScheduledValues: vi.fn() });
  const node = () => ({ connect: vi.fn((target: unknown) => target), disconnect: vi.fn() });
  const buffer = () => ({ ...node(), start: vi.fn(), stop: vi.fn(), loop: false, buffer: null, onended: null as (() => void) | null });
  const gainNode = () => ({ ...node(), gain: parameter() });
  const pannerNode = () => ({ ...node(), positionX: parameter(), positionY: parameter(), positionZ: parameter(), context: {} });
  const source = buffer();
  const gain = gainNode();
  const panner = pannerNode();
  const context = {
    currentTime: 0,
    createBufferSource: vi.fn(buffer).mockReturnValueOnce(source),
    createGain: vi.fn(gainNode).mockReturnValueOnce(gain),
    createBiquadFilter: vi.fn(() => ({ ...node(), gain: parameter(), frequency: parameter() })),
    createPanner: vi.fn(() => ({ ...pannerNode(), context: panner.context })).mockReturnValueOnce(panner),
  };
  panner.context = context;
  const audio = new AudioEngine();
  vi.spyOn(audio, 'ensureContext').mockResolvedValue();
  const internals = audio as unknown as { audioCtx: unknown; sfxGainNode: unknown; worldGainNode: unknown; getSampleBuffer: (url: string) => Promise<AudioBuffer> };
  internals.audioCtx = context;
  internals.sfxGainNode = node();
  internals.worldGainNode = node();
  const decode = vi.spyOn(internals, 'getSampleBuffer').mockResolvedValue({} as AudioBuffer);
  return { audio, source, gain, context, decode, panner };
}

const listener = { x: 0, y: 0, z: 0, acousticZoneId: 'floor:0' };
const position = { ...listener, x: 2, acousticAnchorId: 'sound:one' };

it('starts at the current incline position and cutoff, then smooths motion and barrier changes', async () => {
  const { audio, source, context, panner } = setup();
  audio.setSpatialMode('hrtf');
  audio.setSpatialTransmissionResolver(() => ({ gain: 1, lowpassHz: 800 }));
  const playback = await audio.startOwnedSpatialSample('/step.ogg', { ...position, x: 0.5, z: 0.5 },
    () => listener, 1, 15, new AbortController().signal);
  expect(source.start).toHaveBeenCalledOnce();
  const filter = context.createBiquadFilter.mock.results[0].value;
  for (const [param, value] of [[panner.positionX, 0.5], [panner.positionY, 0.5], [filter.frequency, 800]] as const) {
    expect(param.setValueAtTime).toHaveBeenCalledWith(value, 0);
    expect(param.setValueAtTime).toHaveBeenCalledBefore(source.start);
  }
  audio.setSpatialTransmissionResolver(() => ({ gain: 1, lowpassHz: 20000 }));
  audio.updateSpatialSamples({ ...listener, x: 1 });
  expect(filter.frequency.setTargetAtTime).toHaveBeenLastCalledWith(20000, 0, 0.02);
  expect(panner.positionX.setTargetAtTime).toHaveBeenLastCalledWith(-0.5, 0, expect.any(Number));
  playback!.stop();
});

it('starts a real buffer at zero transmission and reveals the same playback after a grid delta', async () => {
  const { audio, source, gain } = setup();
  const store = new WorldAcousticStore(() => 0);
  const plan = initialEvent.acousticPlan;
  store.apply({ type: 'world_acoustics', reset: false, upserts: [plan], removedIds: [] });
  audio.setSpatialTransmissionResolver(source => store.mix(source.acousticAnchorId!));
  const controller = new AbortController();
  let ended = false;
  const playback = audio.playOwnedSpatialSample('/long.ogg', position, listener, 1, 15, controller.signal).then(value => { ended = true; return value; });
  await vi.waitFor(() => expect(source.start).toHaveBeenCalledOnce());
  expect(gain.gain.setValueAtTime).toHaveBeenLastCalledWith(0, 0);
  expect(ended).toBe(false);
  store.apply({ type: 'world_acoustics', reset: false, upserts: [{ ...plan, gain: 1, lowpassHz: 20000 }], removedIds: [] });
  audio.updateSpatialSamples(listener);
  expect(gain.gain.setTargetAtTime.mock.lastCall![0]).toBeGreaterThan(0);
  expect(source.start).toHaveBeenCalledOnce();
  source.onended!();
  expect(await playback).toBe(true);
  expect(source.disconnect).toHaveBeenCalledOnce();
});

it('uses the latest listener if movement finishes during decoding', async () => {
  const moved = { ...listener, x: 4 };
  const { audio, context, decode } = setup();
  Object.assign(audio, { requestSpatialUpdate: () => audio.updateSpatialSamples(moved) });
  let decoded!: (buffer: AudioBuffer) => void;
  decode.mockImplementation(() => new Promise(resolve => { decoded = resolve; }));
  const pending = audio.startLoopingSpatialSample('/pending.ogg', position, listener, 1, 15);
  await vi.waitFor(() => expect(decode).toHaveBeenCalled());
  audio.updateSpatialSamples(moved);
  decoded({} as AudioBuffer);
  const playback = await pending;
  const panner = context.createPanner.mock.results[0].value;
  expect(panner.positionX.setTargetAtTime.mock.lastCall![0]).toBeLessThan(0);
  playback!.stop();
});

it('catches up with a rider who crossed the listener while the travelator loop loaded', async () => {
  const { audio, context } = setup();
  const riders = new PeerTravelatorAudio({
    canHear: () => true,
    startLoop: (source, ear) => audio.startLoopingSpatialSample('/slide.ogg', source, ear),
    requestSpatialUpdate: () => audio.updateSpatialSamples(listener),
  });
  const peer = { ...listener, id: 'rider', ridingTravelatorId: 'belt' };
  riders.update([{ ...peer, x: 1 }], listener, true);
  riders.update([{ ...peer, x: -1 }], listener, true);
  await vi.waitFor(() => expect(context.createPanner).toHaveBeenCalledOnce());
  const panner = context.createPanner.mock.results[0].value;
  expect(panner.positionX.setTargetAtTime.mock.lastCall![0]).toBeLessThan(0);
  riders.cleanup();
});

it('never starts an abandoned pending decode and releases an active graph on cancellation', async () => {
  const first = setup();
  let decoded!: (buffer: AudioBuffer) => void;
  first.decode.mockImplementation(() => new Promise(resolve => { decoded = resolve; }));
  const pendingController = new AbortController();
  const pending = first.audio.playOwnedSpatialSample('/pending.ogg', position, listener, 1, 15, pendingController.signal);
  await vi.waitFor(() => expect(first.decode).toHaveBeenCalled());
  pendingController.abort();
  decoded({} as AudioBuffer);
  expect(await pending).toBe(false);
  expect(first.context.createBufferSource).not.toHaveBeenCalled();

  const active = setup();
  const activeController = new AbortController();
  const playing = active.audio.playOwnedSpatialSample('/playing.ogg', position, listener, 1, 15, activeController.signal);
  await vi.waitFor(() => expect(active.source.start).toHaveBeenCalledOnce());
  activeController.abort();
  await playing;
  expect(active.source.stop).toHaveBeenCalledOnce();
  expect(active.source.disconnect).toHaveBeenCalledOnce();
});

it.each(['factory', 'connect', 'render', 'start'])('releases a leased playback when buffer %s fails', async failure => {
  const { audio, context, source } = setup();
  const store = new WorldAcousticStore(() => 0);
  const leases = { sendInterest: vi.fn(() => true), applyPlans: (message: Parameters<WorldAcousticStore['apply']>[0]) => store.apply(message) };
  const resolve = vi.fn(() => store.mix('sound:one'));
  const router = new WorldAudioRouter(audio, () => listener, () => true, resolve, leases);
  const fail = () => { throw new Error('Playback graph failed'); };
  if (failure === 'factory') context.createBufferSource.mockReset().mockImplementationOnce(fail);
  if (failure === 'connect') source.connect.mockImplementationOnce(fail);
  if (failure === 'render') resolve.mockImplementationOnce(fail);
  if (failure === 'start') source.start.mockImplementationOnce(fail);

  await router.playSequence(['/owned.ogg'], worldSoundSchema.parse(initialEvent));
  expect(leases.sendInterest.mock.calls).toEqual([['one', 'begin'], ['one', 'release']]);
  expect(source.disconnect).toHaveBeenCalledTimes(failure === 'factory' ? 0 : 1);
  expect(sourceRegistry(context as unknown as AudioContext).sources.size).toBe(0);
  resolve.mockClear();
  audio.updateSpatialSamples(listener);
  expect(resolve).not.toHaveBeenCalled();
});

it('preserves item ownership from a leased event and completes the lease when its registry owner is released', async () => {
  const { audio, source, context } = setup();
  const store = new WorldAcousticStore(() => 0);
  const leases = { sendInterest: vi.fn(() => true), applyPlans: (message: Parameters<WorldAcousticStore['apply']>[0]) => store.apply(message) };
  const router = new WorldAudioRouter(audio, () => listener, () => true, point => store.mix(point.acousticAnchorId!), leases);
  const playback = router.playSequence(['/owned.ogg'], { ...initialEvent, itemId: 'item-owner', acousticAdmission: 'accepted' });
  await vi.waitFor(() => expect(source.start).toHaveBeenCalledOnce());
  const registry = sourceRegistry(context as unknown as AudioContext);
  expect([...registry.sources.values()].map(entry => [entry.ownerId, entry.layer])).toEqual([['item-owner', 'world']]);
  registry.releaseOwner('item-owner');
  await playback;
  expect(source.stop).toHaveBeenCalledOnce();
  expect(registry.sources.size).toBe(0);
  expect(leases.sendInterest.mock.calls).toEqual([['one', 'begin'], ['one', 'release']]);
  router.cleanup();
  expect(source.stop).toHaveBeenCalledOnce();
});

it('renders each carried-clock word from the emission anchor against the listener at decode completion', async () => {
  const { audio, source, context, decode } = setup();
  const store = new WorldAcousticStore(() => 0);
  const leases = { sendInterest: vi.fn(() => true), applyPlans: (message: Parameters<WorldAcousticStore['apply']>[0]) => store.apply(message) };
  let currentListener = { ...listener, x: 4 };
  decode.mockImplementationOnce(async () => {
    currentListener = listener;
    return {} as AudioBuffer;
  });
  const router = new WorldAudioRouter(audio, () => currentListener, () => true, point => store.mix(point.acousticAnchorId!), leases);
  const packet = itemClockAnnounceSchema.parse({
    ...initialEvent, type: 'item_clock_announce', itemId: 'clock', sounds: ['/hour.ogg', '/minute.ogg'],
    range: 12, acousticPlan: { ...initialEvent.acousticPlan, gain: 1, lowpassHz: 20_000 },
  });
  const playback = router.playSequence(packet.sounds, packet);
  await vi.waitFor(() => expect(source.start).toHaveBeenCalledOnce());
  const first = context.createPanner.mock.results[0].value;
  expect(first.positionX.setValueAtTime.mock.lastCall![0]).toBeGreaterThan(0);

  currentListener = { ...listener, x: 4 };
  audio.updateSpatialSamples(currentListener);
  expect(first.positionX.setTargetAtTime.mock.lastCall![0]).toBeLessThan(0);
  source.onended!();

  await vi.waitFor(() => expect(context.createBufferSource).toHaveBeenCalledTimes(2));
  const secondSource = context.createBufferSource.mock.results[1].value;
  expect(secondSource.start).toHaveBeenCalledOnce();
  const second = context.createPanner.mock.results[1].value;
  expect(second.positionX.setValueAtTime.mock.lastCall![0]).toBeLessThan(0);
  const registry = sourceRegistry(context as unknown as AudioContext);
  expect([...registry.sources.values()]).toEqual([expect.objectContaining({
    ownerId: 'clock', acousticAnchorId: 'sound:one', position: expect.objectContaining({ x: 2 }),
  })]);
  expect(leases.sendInterest.mock.calls).toEqual([['one', 'begin']]);
  secondSource.onended!();
  await playback;
  expect(leases.sendInterest.mock.calls).toEqual([['one', 'begin'], ['one', 'release']]);
  expect(registry.sources.size).toBe(0);
});
