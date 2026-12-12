import { describe, expect, it, vi } from 'vitest';
import { AudioEngine } from './audioEngine';

describe('moving spatial sample loops', () => {
  it('uses the shared world mix as source and listener move, and stops only once', async () => {
    const parameter = () => ({ value: 0, setValueAtTime: vi.fn(), setTargetAtTime: vi.fn() });
    const node = () => ({ connect: vi.fn((target: unknown) => target), disconnect: vi.fn() });
    const bufferSource = { ...node(), start: vi.fn(), stop: vi.fn(), loop: false, buffer: null };
    const gain = { ...node(), gain: parameter() };
    const filter = { ...node(), frequency: parameter() };
    const panner = { ...node(), positionX: parameter(), positionY: parameter(), positionZ: parameter(), context: {} };
    const context = {
      currentTime: 0,
      createBufferSource: () => bufferSource,
      createGain: () => gain,
      createBiquadFilter: () => filter,
      createPanner: () => panner,
    };
    panner.context = context;
    const audio = new AudioEngine();
    vi.spyOn(audio, 'ensureContext').mockResolvedValue();
    const internals = audio as unknown as {
      audioCtx: unknown; sfxGainNode: unknown; worldGainNode: unknown;
      getSampleBuffer: (url: string) => Promise<AudioBuffer>;
    };
    internals.audioCtx = context;
    internals.sfxGainNode = node();
    internals.worldGainNode = node();
    vi.spyOn(internals, 'getSampleBuffer').mockResolvedValue({} as AudioBuffer);
    const transmission = vi.fn(() => ({ gain: 0.5, lowpassHz: 5000 }));
    audio.setSpatialTransmissionResolver(transmission);
    const listener = { x: 0, y: 0, z: 0, acousticZoneId: 'floor:0' };
    const loop = await audio.startLoopingSpatialSample('/slide.ogg', { ...listener, x: 3 }, listener, 0.7);
    expect(loop).not.toBeNull();
    expect(bufferSource.loop).toBe(true);
    expect(bufferSource.start).toHaveBeenCalledOnce();
    expect(panner.connect).toHaveBeenCalledWith(internals.worldGainNode);
    loop!.updateSource({ ...listener, x: 8, z: 1, acousticZoneId: 'floor:1' });
    const movedListener = { ...listener, x: 2 };
    audio.updateSpatialSamples(movedListener);
    expect(transmission).toHaveBeenLastCalledWith(
      { ...listener, x: 8, z: 1, acousticZoneId: 'floor:1' }, movedListener,
    );
    expect(filter.frequency.setTargetAtTime).toHaveBeenLastCalledWith(5000, 0, 0.02);
    loop!.stop();
    loop!.stop();
    expect(bufferSource.stop).toHaveBeenCalledOnce();
    transmission.mockClear();
    audio.updateSpatialSamples(listener);
    expect(transmission).not.toHaveBeenCalled();
  });
});

it('keeps overlapping buffer instances independent and completes only the matching playback', async () => {
  const param = () => ({ value: 0, cancelScheduledValues: vi.fn(), setValueAtTime: vi.fn(), setTargetAtTime: vi.fn() });
  const node = () => ({ get context() { return context; }, connect: vi.fn((target: unknown) => target), disconnect: vi.fn() });
  const sources: Array<{ onended: null | (() => void); start: ReturnType<typeof vi.fn>; stop: ReturnType<typeof vi.fn> }> = [];
  const context = {
    currentTime: 0,
    createBufferSource: () => {
      const source = { ...node(), buffer: null, loop: false, onended: null as null | (() => void), start: vi.fn(), stop: vi.fn(() => source.onended?.()) };
      sources.push(source); return source;
    },
    createGain: () => ({ ...node(), gain: param() }),
    createBiquadFilter: () => ({ ...node(), frequency: param() }),
    createPanner: () => ({ ...node(), positionX: param(), positionY: param(), positionZ: param() }),
  };
  const audio = new AudioEngine(); vi.spyOn(audio, 'ensureContext').mockResolvedValue();
  const internals = audio as unknown as { audioCtx: unknown; sfxGainNode: unknown; getSampleBuffer: (url: string) => Promise<AudioBuffer> };
  internals.audioCtx = context; internals.sfxGainNode = node();
  vi.spyOn(internals, 'getSampleBuffer').mockResolvedValue({} as AudioBuffer);
  const listener = { x: 0, y: 0, z: 0, acousticZoneId: 'floor:0' };
  const loop = await audio.startLoopingSpatialSample('/same.ogg', listener, listener);
  let completed = false;
  const oneShot = audio.playOwnedSpatialSample('/same.ogg', listener, listener, 1, 15, new AbortController().signal)
    .then(() => { completed = true; });
  await Promise.resolve(); await Promise.resolve();
  expect(sources).toHaveLength(2); expect(completed).toBe(false);
  sources[1].onended?.(); await oneShot;
  expect(completed).toBe(true); expect(sources[0].stop).not.toHaveBeenCalled();
  loop!.stop(); loop!.stop();
  expect(sources[0].stop).toHaveBeenCalledOnce();
});
