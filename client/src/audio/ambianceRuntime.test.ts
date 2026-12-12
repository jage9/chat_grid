import { WorldAcousticStore } from './worldAcoustics';
import { afterEach, describe, expect, it, vi } from 'vitest';
import type { AudioEngine, SpatialAudioPosition } from './audioEngine';
import {
  AmbianceRuntime,
  getAmbianceNearestPoint,
  resolveAmbianceSpatialResolution,
} from './ambianceRuntime';
import type { AmbianceRegion } from '../state/gameState';
import { SPATIAL_TIME_CONSTANT_SECONDS } from './spatial';
import { createSpatialUpdates } from './spatialUpdates';

type FakeParam = {
  value: number;
  setTargetAtTime: ReturnType<typeof vi.fn>;
};

function param(value = 0): FakeParam {
  return {
    value,
    setTargetAtTime: vi.fn(function (this: FakeParam, next: number) {
      this.value = next;
    }),
  };
}

function node<T extends object>(extra: T): T & { connect: ReturnType<typeof vi.fn>; disconnect: ReturnType<typeof vi.fn> } {
  const result = {
    ...extra,
    connect: vi.fn(() => result),
    disconnect: vi.fn(),
  } as T & { connect: ReturnType<typeof vi.fn>; disconnect: ReturnType<typeof vi.fn> };
  return result;
}

class FakeAudioContext {
  state = 'running';
  currentTime = 0;
  destination = {};
  readonly gains: Array<ReturnType<typeof node>> = [];
  readonly panners: Array<ReturnType<typeof node>> = [];
  readonly sources: Array<ReturnType<typeof node>> = [];
  createGain() {
    const gain = node({ gain: param(1) });
    this.gains.push(gain);
    return gain;
  }
  createBiquadFilter() {
    return node({ type: 'lowpass', frequency: param(20_000) });
  }
  createPanner() {
    const panner = node({
      context: this,
      positionX: param(),
      positionY: param(),
      positionZ: param(),
    });
    this.panners.push(panner);
    return panner;
  }
  createMediaElementSource(element: HTMLAudioElement) {
    return node({ context: this, element });
  }
  decodeAudioData = vi.fn(async () => ({} as AudioBuffer));
  createBufferSource() {
    const source = node({
      buffer: null,
      loop: false,
      start: vi.fn(),
      stop: vi.fn(),
    });
    this.sources.push(source);
    return source;
  }
}

type FakeMedia = {
  duration: number;
  currentTime: number;
  readyState: number;
  addEventListener: ReturnType<typeof vi.fn>;
  removeEventListener: ReturnType<typeof vi.fn>;
  src: string;
  loop: boolean;
  preload: string;
  crossOrigin: string;
  paused: boolean;
  play: ReturnType<typeof vi.fn>;
  pause: ReturnType<typeof vi.fn>;
  removeAttribute: ReturnType<typeof vi.fn>;
  load: ReturnType<typeof vi.fn>;
};

function installMedia(): { media: FakeMedia[]; restore: () => void } {
  const media: FakeMedia[] = [];
  const OriginalAudio = globalThis.Audio;
  vi.stubGlobal('Audio', vi.fn(function (url: string) {
    const element: FakeMedia = {
      duration: 30, currentTime: 0, readyState: 1, addEventListener: vi.fn(), removeEventListener: vi.fn(),
      src: url,
      loop: false,
      preload: '',
      crossOrigin: '',
      paused: true,
      play: vi.fn(() => {
        element.paused = false;
        return Promise.resolve();
      }),
      pause: vi.fn(() => { element.paused = true; }),
      removeAttribute: vi.fn(),
      load: vi.fn(),
    };
    media.push(element);
    return element;
  }));
  return { media, restore: () => vi.stubGlobal('Audio', OriginalAudio) };
}

function region(overrides: Partial<AmbianceRegion> = {}): AmbianceRegion {
  return {
    id: 'region-a',
    name: 'Water',
    soundId: 'water',
    startZ: 0, endZ: 0,
    startX: 2,
    startY: 2,
    endX: 4,
    endY: 4,
    volume: 50,
    fadeDistance: 4,
    ...overrides,
  };
}

function listener(overrides: Partial<SpatialAudioPosition> = {}): SpatialAudioPosition {
  return { x: 3, y: 3, z: 0, acousticZoneId: 'floor:0', ...overrides };
}

function makeAudio(context: FakeAudioContext): AudioEngine {
  return {
    context,
    ensureContext: vi.fn(async () => undefined),
    getOutputDestinationNode: vi.fn(() => context.destination),
  } as unknown as AudioEngine;
}

afterEach(() => vi.unstubAllGlobals());

describe('ambiance volume geometry', () => {
  it('clamps all three volume axes and fades above and below fractional heights', () => {
    const volume = region({ startZ: -2, endZ: 8 });
    const inside = listener({ z: 3.5 });
    expect(resolveAmbianceSpatialResolution(volume, inside)).toMatchObject({ inside: true, distance: 0, falloff: 1, source: { x: 3, y: 3, z: 3.5 } });
    for (const z of [-3.5, 9.5]) {
      const outside = listener({ z });
      expect(resolveAmbianceSpatialResolution(volume, outside)).toMatchObject({ inside: false, distance: 1.5, falloff: 0.390625 });
    }
    expect(getAmbianceNearestPoint(volume, listener({ x: 7, y: 1, z: 9.5 }))).toEqual({ x: 4, y: 2, z: 8 });
  });
  it('fades flat volumes above and below their elevation for every listener', () => {
    const water = region();
    for (const z of [-2, 2]) {
      const rider = listener({ z, acousticZoneId: 'elevator:car' });
      const resolved = resolveAmbianceSpatialResolution(water, rider)!;
      expect(resolved.inside).toBe(false);
      expect(resolved.distance).toBe(2);
      expect(resolved.falloff).toBe(0.25);
      expect(resolved.source.z).toBe(0);
      expect(resolveAmbianceSpatialResolution(water, listener({ z, acousticZoneId: `floor:${z}` }))).toEqual(resolved);
    }
    expect(resolveAmbianceSpatialResolution(water, listener({ z: 5, acousticZoneId: 'elevator:car' }))!.falloff).toBe(0);
  });

  it('treats every inclusive edge cell as inside and centered', () => {
    const item = region();
    const resolved = resolveAmbianceSpatialResolution(item, listener({ x: 4, y: 2 }))!;

    expect(resolved.inside).toBe(true);
    expect(resolved.distance).toBe(0);
    expect(resolved.falloff).toBe(1);
    expect(resolved.volume).toBe(0.5);
    expect(resolved.source).toMatchObject({ x: 4, y: 2, z: 0, acousticZoneId: 'floor:0' });
  });

  it('uses the nearest rectangle point for a strong squared fade and direction', () => {
    const item = region({ startX: 10, startY: 10, endX: 14, endY: 14, fadeDistance: 4 });
    const resolved = resolveAmbianceSpatialResolution(item, listener({ x: 8, y: 12 }))!;

    expect(getAmbianceNearestPoint(item, listener({ x: 8, y: 12 }))).toEqual({ x: 10, y: 12, z: 0 });
    expect(resolved.distance).toBe(2);
    expect(resolved.falloff).toBe(0.25);
    expect(resolved.source.x).toBe(10);
    expect(resolved.source.y).toBe(12);
  });

  it('keeps zero fade distance full only inside the rectangle', () => {
    const item = region({ fadeDistance: 0 });
    expect(resolveAmbianceSpatialResolution(item, listener({ x: 3, y: 3 }))!.falloff).toBe(1);
    expect(resolveAmbianceSpatialResolution(item, listener({ x: 5, y: 3 }))!.falloff).toBe(0);
  });
});

describe('AmbianceRuntime', () => {
  it('seeks independent selections sharing a recording and replaces a repeated track', () => {
    vi.stubGlobal('performance', { now: () => 1000 });
    const { media } = installMedia();
    const runtime = new AmbianceRuntime(makeAudio(new FakeAudioContext()), () => ({ gain: 1, lowpassHz: 20000 }));
    const track = (id: string, sequence: number, elapsedMs: number) => region({
      id, soundId: 'sound:mix', soundPlaybackReceivedAt: performance.now(),
      soundPlayback: { kind: 'playlist', entryKind: 'recording', url: '/sounds/clock.ogg', sequence, elapsedMs },
    });
    const b = track('b', 2, 5000);
    runtime.update([track('a', 1, 2000), b], listener(), true);
    expect(media).toHaveLength(2);
    expect(media[0].currentTime).toBe(2);
    expect(media[1].currentTime).toBe(5);
    expect(media[0].loop).toBe(false);
    runtime.update([track('a', 3, 0), b], listener(), true);
    expect(media).toHaveLength(3);
    expect(media[0].pause).toHaveBeenCalled();
    expect(media[1].pause).not.toHaveBeenCalled();
    runtime.cleanup();
  });
  it.each([
    { startZ: 0, endZ: 0, z: -1.5, sourceZ: 0 },
    { startZ: 0, endZ: 0, z: 1.5, sourceZ: 0 },
    { startZ: -2, endZ: 8, z: -3.5, sourceZ: -2 },
    { startZ: -2, endZ: 8, z: 9.5, sourceZ: 8 },
  ])('plays the nearest volume point with vertical fade at $z for $startZ–$endZ', ({ startZ, endZ, z, sourceZ }) => {
    const context = new FakeAudioContext();
    const media = installMedia().media;
    const acoustic = vi.fn(() => ({ gain: 0.4, lowpassHz: 900 }));
    const runtime = new AmbianceRuntime(makeAudio(context), acoustic);
    runtime.setTypes([{ id: 'water', title: 'Water', url: '/sounds/water.ogg' }]);
    const volume = region({ startZ, endZ });
    const position = listener({ z, acousticZoneId: `floor:${Math.floor(z)}` });
    runtime.update([volume], position, true);
    expect(media).toHaveLength(1);
    expect(acoustic).toHaveBeenLastCalledWith(
      expect.objectContaining({ z: sourceZ, acousticAnchorId: 'ambiance:region-a' }), position,
    );
    expect((context.gains[0] as unknown as { gain: FakeParam }).gain.value).toBeCloseTo(0.078125);
    acoustic.mockReturnValue({ gain: 0, lowpassHz: 20 });
    runtime.update([volume], position, true);
    expect((context.gains[0] as unknown as { gain: FakeParam }).gain.value).toBe(0);
    expect(media).toHaveLength(1);
    runtime.cleanup();
  });
  it('uses the exact incline pose for flat volumes even across the integer player elevation', () => {
    const context = new FakeAudioContext();
    installMedia();
    const acoustic = vi.fn(() => ({ gain: 1, lowpassHz: 20_000 }));
    const runtime = new AmbianceRuntime(makeAudio(context), acoustic);
    runtime.setTypes([{ id: 'water', title: 'Water', url: '/sounds/water.ogg' }]);
    const store = new WorldAcousticStore();
    store.apply({ type: 'world_acoustics', reset: false, upserts: [], removedIds: [],
      listenerContext: { position: { x: 2.5, y: 3, z: 0.5 } } });
    runtime.update([region()], store.listenerAt(listener({ z: 1 })), true);
    expect(acoustic).toHaveBeenLastCalledWith(expect.objectContaining({ x: 2.5, z: 0 }), expect.objectContaining({ x: 2.5, z: 0.5 }));
    expect((context.gains[0] as unknown as { gain: FakeParam }).gain.value).toBeCloseTo(0.3828125);
    runtime.cleanup();
  });
  it.each([0, 40])('keeps one source and playhead across vertical movement and edits to a volume ending at %s', async (endZ) => {
    const context = new FakeAudioContext();
    const media = installMedia().media;
    const acoustic = vi.fn(() => ({ gain: 1, lowpassHz: 20_000 }));
    const runtime = new AmbianceRuntime(makeAudio(context), acoustic);
    runtime.setTypes([{ id: 'water', title: 'Water', url: '/sounds/water.ogg' }]);
    const volume = region({ startZ: 0, endZ });
    runtime.update([volume], listener(), true);
    await Promise.resolve();
    for (const z of endZ === 0 ? [-1.5, 0.5, 1.5] : [5.5, 20, 40]) runtime.update([volume], listener({ z }), true);
    runtime.update([{ ...volume, endZ: endZ + 5 }], listener({ z: endZ + 4.5 }), true);
    expect(media).toHaveLength(1);
    expect(media[0].play).toHaveBeenCalledOnce();
    expect(media[0].pause).not.toHaveBeenCalled();
    expect(context.panners).toHaveLength(1);
    expect(acoustic).toHaveBeenLastCalledWith(expect.objectContaining({ z: endZ + 4.5, acousticAnchorId: 'ambiance:region-a' }), expect.objectContaining({ z: endZ + 4.5 }));
    acoustic.mockReturnValue({ gain: 0, lowpassHz: 20 });
    runtime.update([volume], listener({ z: endZ / 2 }), true);
    expect((context.gains[0] as unknown as { gain: FakeParam }).gain.value).toBe(0);
    runtime.cleanup();
  });
  it('smooths movement and fades to silence before releasing an out-of-range loop', () => {
    const context = new FakeAudioContext();
    const media = installMedia().media;
    const runtime = new AmbianceRuntime(makeAudio(context), () => ({ gain: 1, lowpassHz: 20_000 }));
    runtime.setTypes([{ id: 'water', title: 'Water', url: '/sounds/water.ogg' }]);
    runtime.update([region()], listener(), true);
    const gain = (context.gains[0] as unknown as { gain: FakeParam }).gain;
    runtime.update([region()], listener({ x: 6 }), true);
    expect(gain.setTargetAtTime).toHaveBeenLastCalledWith(0.125, 0, SPATIAL_TIME_CONSTANT_SECONDS);
    const pan = context.panners[0] as unknown as { positionX: FakeParam };
    expect(pan.positionX.setTargetAtTime.mock.calls.at(-1)?.[2]).toBe(SPATIAL_TIME_CONSTANT_SECONDS);

    runtime.update([region()], listener({ x: 8 }), true);
    expect(gain.setTargetAtTime).toHaveBeenLastCalledWith(0, 0, SPATIAL_TIME_CONSTANT_SECONDS);
    expect(media[0].pause).not.toHaveBeenCalled();
    context.currentTime = SPATIAL_TIME_CONSTANT_SECONDS * 3;
    runtime.update([region()], listener({ x: 7 }), true);
    expect(media).toHaveLength(1);
    expect(media[0].pause).not.toHaveBeenCalled();
    runtime.update([region()], listener({ x: 8 }), true);
    context.currentTime += SPATIAL_TIME_CONSTANT_SECONDS * 6;
    runtime.update([region()], listener({ x: 8 }), true);
    expect(media[0].pause).toHaveBeenCalledOnce();
    runtime.cleanup();
  });

  it('retires a distant loop without another wake-up if the audio clock stops mid-fade', async () => {
    vi.useFakeTimers();
    const context = new FakeAudioContext();
    const media = installMedia().media;
    const audio = makeAudio(context);
    const runtime = new AmbianceRuntime(audio, () => ({ gain: 1, lowpassHz: 20_000 }));
    const updates = createSpatialUpdates(() => runtime.update([region()], listener({ x: 8 }), true));
    Object.assign(audio, { requestSpatialUpdate: updates.request });
    try {
      runtime.setTypes([{ id: 'water', title: 'Water', url: '/sounds/water.ogg' }]);
      runtime.update([region()], listener(), true);
      updates.request();
      await vi.advanceTimersByTimeAsync(0);
      expect(media[0].paused).toBe(false);
      context.state = 'suspended';
      await vi.advanceTimersByTimeAsync(1000);
      expect(media[0].paused).toBe(true);
      expect(vi.getTimerCount()).toBe(0);
    } finally {
      updates.cancel();
      runtime.cleanup();
      vi.useRealTimers();
    }
  });

  it('allows overlapping regions, applies acoustic gain, and does not restart loops per frame', async () => {
    const context = new FakeAudioContext();
    const audio = makeAudio(context);
    const mediaInstall = installMedia();
    const acoustic = vi.fn(() => ({ gain: 0.4, lowpassHz: 900 }));
    const runtime = new AmbianceRuntime(audio, acoustic);
    runtime.setTypes([{ id: 'water', title: 'Water', url: '/sounds/water.ogg' }]);
    const first = region();
    const second = region({ id: 'region-b', startX: 3, startY: 3, endX: 5, endY: 5 });

    runtime.update([first, second], listener(), true);
    await Promise.resolve();
    await Promise.resolve();
    expect(mediaInstall.media).toHaveLength(1);
    expect(mediaInstall.media[0].play).toHaveBeenCalledOnce();
    expect(context.panners).toHaveLength(2);
    const outputGains = context.gains.filter((gain) => (gain as unknown as { gain: FakeParam }).gain.setTargetAtTime.mock.calls.length);
    expect(outputGains.map((gain) => (gain as unknown as { gain: FakeParam }).gain.value)).toEqual([0.2, 0.2]);

    runtime.update([first, second], listener({ x: 6, y: 3 }), true);
    expect(mediaInstall.media[0].play).toHaveBeenCalledOnce();
    expect((context.gains[0] as unknown as { gain: FakeParam }).gain.value).toBeCloseTo(0.05);
    expect((context.panners[0] as unknown as { positionX: FakeParam }).positionX.value).toBeLessThan(0);
    expect(acoustic).toHaveBeenCalledWith(
      expect.objectContaining({ x: 4, y: 3, z: 0, acousticZoneId: 'floor:0' }),
      expect.objectContaining({ x: 6, y: 3, z: 0, acousticZoneId: 'floor:0' }),
    );
    runtime.cleanup();
  });

  it('starts a prepared teleport destination silently and joins it on arrival without restarting', async () => {
    const context = new FakeAudioContext();
    const mediaInstall = installMedia();
    const runtime = new AmbianceRuntime(makeAudio(context), () => ({ gain: 1, lowpassHz: 20_000 }));
    runtime.setTypes([{ id: 'water', title: 'Water', url: '/sounds/water.ogg' }, { id: 'wind', title: 'Wind', url: '/sounds/wind.ogg' }]);
    const destination = region();
    const passing = region({ id: 'region-b', soundId: 'wind', startX: 12, endX: 14 });
    const preparation = { ids: new Set(['ambiance:region-a']) };

    runtime.update([destination, passing], listener({ x: 30 }), true, preparation);
    await Promise.resolve();
    expect(mediaInstall.media.map(media => media.src)).toEqual(['/sounds/water.ogg']);
    expect(mediaInstall.media[0].play).toHaveBeenCalledOnce();
    const gain = (context.gains.find(node => (node as unknown as { gain: FakeParam }).gain.setTargetAtTime.mock.calls.length) as unknown as { gain: FakeParam }).gain;
    expect(gain.value).toBe(0);

    // The grid did not prepare the region the trip passes, so it is not opened.
    runtime.update([destination, passing], listener({ x: 13 }), true, preparation);
    expect(mediaInstall.media).toHaveLength(1);

    runtime.update([destination, passing], listener(), true);
    expect(mediaInstall.media).toHaveLength(1);
    expect(mediaInstall.media[0].play).toHaveBeenCalledOnce();
    expect(gain.value).toBe(0.5);
    runtime.cleanup();
  });

  it('plays a library ambiance at its library volume', async () => {
    const context = new FakeAudioContext();
    const mediaInstall = installMedia();
    const runtime = new AmbianceRuntime(makeAudio(context), () => ({ gain: 1, lowpassHz: 20_000 }),
      reference => reference === 'sound:rain' ? { id: 'rain', title: 'Rain', url: '/rain.ogg', kind: 'recording', volume: 25 } : undefined);
    runtime.update([region({ soundId: 'sound:rain' })], listener(), true);
    await Promise.resolve();
    await Promise.resolve();
    expect(mediaInstall.media).toHaveLength(1);
    const outputGains = context.gains.filter((gain) => (gain as unknown as { gain: FakeParam }).gain.setTargetAtTime.mock.calls.length);
    expect(outputGains.map((gain) => (gain as unknown as { gain: FakeParam }).gain.value)).toEqual([0.125]);
    runtime.cleanup();
  });

  it('fades and releases distant sources vertically and stops them on a layer toggle', async () => {
    const context = new FakeAudioContext();
    const audio = makeAudio(context);
    const mediaInstall = installMedia();
    const runtime = new AmbianceRuntime(audio, () => ({ gain: 1, lowpassHz: 20_000 }));
    runtime.setTypes([{ id: 'water', title: 'Water', url: '/sounds/water.ogg' }]);
    runtime.update([region()], listener(), true);
    await Promise.resolve();
    await Promise.resolve();
    runtime.update([region()], listener({ z: 40, acousticZoneId: 'floor:40' }), true);
    expect(mediaInstall.media[0].pause).not.toHaveBeenCalled();
    context.currentTime = SPATIAL_TIME_CONSTANT_SECONDS * 6;
    runtime.update([region()], listener({ z: 40, acousticZoneId: 'floor:40' }), true);
    expect(mediaInstall.media[0].pause).toHaveBeenCalledOnce();
    expect(context.panners[0].disconnect).toHaveBeenCalledOnce();

    runtime.update([region()], listener(), true);
    await Promise.resolve();
    await Promise.resolve();
    expect(mediaInstall.media).toHaveLength(2);
    runtime.update([region()], listener(), false);
    expect(mediaInstall.media[1].pause).toHaveBeenCalledOnce();
  });

  it('invalidates a late play promise after cleanup, and the instance can reconnect', async () => {
    const context = new FakeAudioContext();
    const audio = makeAudio(context);
    const mediaInstall = installMedia();
    let resolvePlay: (() => void) | null = null;
    mediaInstall.media.length = 0;
    mediaInstall.restore();
    vi.stubGlobal('Audio', vi.fn(function (url: string) {
      const element = {
        src: url,
        loop: false,
        preload: '',
        crossOrigin: '',
        paused: true,
        play: vi.fn(() => new Promise<void>((resolve) => {
          resolvePlay = () => {
            element.paused = false;
            resolve();
          };
        })),
        pause: vi.fn(),
        removeAttribute: vi.fn(),
        load: vi.fn(),
      } as unknown as FakeMedia;
      mediaInstall.media.push(element);
      return element;
    }));
    const runtime = new AmbianceRuntime(audio, () => ({ gain: 1, lowpassHz: 20_000 }));
    runtime.setTypes([{ id: 'water', title: 'Water', url: '/sounds/water.ogg' }]);
    runtime.update([region()], listener(), true);
    runtime.cleanup();
    (resolvePlay as (() => void) | null)?.();
    await Promise.resolve();
    expect(mediaInstall.media[0].pause).toHaveBeenCalledOnce();

    runtime.update([region()], listener(), true);
    await Promise.resolve();
    await Promise.resolve();
    expect(mediaInstall.media).toHaveLength(2);
    expect(mediaInstall.media[1].play).toHaveBeenCalledOnce();
  });

  it('bounds repeated media play failures instead of retrying every frame', async () => {
    const context = new FakeAudioContext();
    const audio = makeAudio(context);
    const mediaInstall = installMedia();
    mediaInstall.restore();
    const play = vi.fn(() => Promise.reject(new Error('blocked')));
    vi.stubGlobal('Audio', vi.fn(function (url: string) {
      return {
        src: url,
        loop: false,
        preload: '',
        crossOrigin: '',
        paused: true,
        play,
        pause: vi.fn(),
        removeAttribute: vi.fn(),
        load: vi.fn(),
      };
    }));
    const runtime = new AmbianceRuntime(audio, () => ({ gain: 1, lowpassHz: 20_000 }));
    runtime.setTypes([{ id: 'water', title: 'Water', url: '/sounds/water.ogg' }]);
    runtime.update([region()], listener(), true);
    await Promise.resolve();
    await Promise.resolve();
    for (let index = 0; index < 20; index += 1) runtime.update([region()], listener(), true);
    expect(play).toHaveBeenCalledOnce();
    runtime.cleanup();
  });
});
