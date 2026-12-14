import { sourceRegistry } from './sourceRegistry';
import { describe, expect, it, vi } from 'vitest';
import { configureSpatialAudio } from './spatial';
import { createSpatialUpdates } from './spatialUpdates';
import { travelPosition } from './teleportTransition';
import type { WorldItem } from '../state/gameState';
import { isItemEmitPlaybackEligible, ItemEmitRuntime, resolveItemEmitSound } from './itemEmitRuntime';
import { emitterTimelinePosition } from './itemSoundSource';
import { ChannelRoutes } from './channelRoutes';
import { RadioStationRuntime } from '../items/types/radio_station/runtime';

function param(value = 0) {
  return {
    value,
    setTargetAtTime: vi.fn(function (this: { value: number }, next: number) { this.value = next; }),
    setValueAtTime: vi.fn(function (this: { value: number }, next: number) { this.value = next; }),
    cancelScheduledValues: vi.fn(),
    linearRampToValueAtTime: vi.fn(function (this: { value: number }, next: number) { this.value = next; }),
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
  currentTime = 0;
  destination = {};

  createGain() {
    return node({ gain: param(1) });
  }

  createBiquadFilter() {
    return node({ type: 'lowpass', frequency: param(20_000), Q: param(0.7) });
  }

  createPanner() {
    return node({
      context: this,
      positionX: param(),
      positionY: param(),
      positionZ: param(),
    });
  }

  createMediaElementSource(element: HTMLAudioElement) {
    return node({ context: this, element });
  }
}

function makeAudio(context: FakeAudioContext) {
  return {
    context,
    ensureContext: vi.fn(async () => undefined),
    getOutputDestinationNode: vi.fn(() => context.destination),
  } as never;
}

function installMedia(): { media: Array<{ pause: ReturnType<typeof vi.fn> }>; restore: () => void } {
  const media: Array<{ pause: ReturnType<typeof vi.fn> }> = [];
  const originalAudio = globalThis.Audio;
  vi.stubGlobal('Audio', vi.fn(function (url: string) {
    const element = {
      src: url,
      loop: false,
      preload: 'none',
      crossOrigin: 'anonymous',
      paused: true,
      currentTime: 0,
      duration: Number.NaN,
      playbackRate: 1,
      play: vi.fn(() => {
        element.paused = false;
        return Promise.resolve();
      }),
      pause: vi.fn(() => { element.paused = true; }),
      addEventListener: vi.fn(),
      removeEventListener: vi.fn(),
      load: vi.fn(),
    };
    media.push(element);
    return element;
  }));
  return { media, restore: () => vi.stubGlobal('Audio', originalAudio) };
}

function item(type: string, params: Record<string, unknown> = {}, emitSound?: string): WorldItem {
  return {
    id: `${type}-1`,
    type,
    title: type,
    x: 1,
    y: 1,
    z: 0,
    createdBy: 'user-1',
    updatedBy: 'user-1',
    createdAt: 1,
    updatedAt: 1,
    version: 1,
    capabilities: [],
    emitSound,
    params,
    occupiedOffsets: [{ x: 0, y: 0 }],
  };
}

describe('generic item emit playback eligibility', () => {
  it('maps grid elapsed time to a track position or the remaining loop gap', () => {
    expect(emitterTimelinePosition(12_000, 0, 0, 30, 1, 5)).toEqual({
      kind: 'play', mediaSeconds: 12,
    });
    expect(emitterTimelinePosition(32_000, 0, 0, 30, 1, 5)).toEqual({
      kind: 'gap', waitSeconds: 3,
    });
  });

  it('accounts for initial delay, playback rate, and time since receipt', () => {
    expect(emitterTimelinePosition(2_000, 0, 5, 30, 2, 5)).toEqual({
      kind: 'gap', waitSeconds: 3,
    });
    expect(emitterTimelinePosition(7_000, 500, 5, 30, 2, 5)).toEqual({
      kind: 'play', mediaSeconds: 5,
    });
  });

  it('plays an emitter passed midway through vertical list travel', async () => {
    const media = installMedia();
    try {
      const runtime = new ItemEmitRuntime(makeAudio(new FakeAudioContext()), path => path,
        () => ({ range: 5, directional: false, facingDeg: 0 }));
      const beacon = { ...item('widget', { emitSound: '/sounds/beacon.ogg' }), z: 40 };
      const trip = { origin: { x: 1, y: 1, z: 0 }, destination: { x: 1, y: 1, z: 80 }, startedAtMs: 0, durationMs: 3000 };
      await runtime.sync([beacon], travelPosition(trip, 0));
      expect(media.media).toHaveLength(0);
      await runtime.sync([beacon], travelPosition(trip, 1500));
      expect(media.media).toHaveLength(1);
      expect(media.media[0]).toHaveProperty('paused', false);
      await runtime.sync([beacon], travelPosition(trip, 3000));
      expect(media.media[0].pause).toHaveBeenCalledOnce();
    } finally {
      media.restore();
    }
  });

  it.each(['generic', 'radio'] as const)('keeps one station connection for %s local playback and two channel transmitters', async (kind) => {
    const media = installMedia();
    const originalWindow = globalThis.window;
    vi.stubGlobal('window', { setTimeout, clearTimeout });
    const context = new FakeAudioContext() as unknown as AudioContext;
    const listener = { x: 1, y: 1, z: 0 };
    const first = { ...item('radio_station'), soundPlayback: { kind: 'stream', url: 'https://radio.test/live', elapsedMs: 0 } } as WorldItem;
    const second = { ...first, id: 'second', params: { ...first.params, channelLocal: false, channelSend: 'lobby' } };
    const items = [first, second];
    const runtime = kind === 'generic' ? new ItemEmitRuntime(makeAudio(context as unknown as FakeAudioContext), path => path,
      () => ({ range: 5, directional: false, facingDeg: 0 }),
      entry => ({ gain: channels.localGain(`item:${entry.id}:emit`), lowpassHz: 20_000 }))
      : new RadioStationRuntime(makeAudio(context as unknown as FakeAudioContext),
        () => ({ range: 5, directional: false, facingDeg: 0 }),
        entry => ({ gain: channels.localGain(`item:${entry.id}:emit`), lowpassHz: 20_000 }));
    const channels = new ChannelRoutes({
      item: id => items.find(entry => entry.id === id),
      spatialConfig: () => ({ range: 5, directional: false, facingDeg: 0 }),
      acousticMix: () => ({ gain: 1, lowpassHz: 20_000 }),
      mediaOutput: () => context.destination, mediaUrl: url => url,
    });
    try {
      await runtime.sync(items, listener);
      channels.setRoutes({ type: 'channel_routes', outputs: [{ channelId: 'lobby', gain: 1 }],
        inputs: items.map(entry => ({ id: entry.id, itemId: entry.id, kind: 'media', channelId: 'lobby', gain: 1 })) });
      channels.update(context, [], listener);
      expect(media.media).toHaveLength(1);
      expect(channels.size).toBe(2);
      const outputs = runtime as unknown as { outputs?: Map<string, { gain: { gain: { value: number } } }>; itemRadioOutputs?: Map<string, { gain: { gain: { value: number } } }> };
      const output = (outputs.outputs ?? outputs.itemRadioOutputs)!.get(first.id)!;
      const worldItems = new Map(items.map(entry => [entry.id, entry]));
      runtime.updateSpatialAudio(worldItems, listener);
      const normalGain = output.gain.gain.value;
      expect(normalGain).toBeGreaterThan(0);
      channels.setRoutes({ type: 'channel_routes', outputs: [{ channelId: 'lobby', sourceId: `item:${first.id}:emit`, gain: 1, localGain: 0 }], inputs: [] });
      runtime.updateSpatialAudio(worldItems, listener);
      expect(output.gain.gain.value).toBe(0);
      channels.setRoutes({ type: 'channel_routes', outputs: [], inputs: [] });
      runtime.updateSpatialAudio(worldItems, listener);
      expect(output.gain.gain.value).toBe(normalGain);
      expect(media.media).toHaveLength(1);
      expect(media.media[0].pause).not.toHaveBeenCalled();
      runtime.cleanup(first.id);
      expect(media.media[0].pause).not.toHaveBeenCalled();
      channels.clear();
      expect(media.media[0].pause).toHaveBeenCalledOnce();
    } finally {
      runtime.cleanup(first.id); channels.clear(); media.restore(); vi.stubGlobal('window', originalWindow);
    }
  });

  it('starts delayed media on time after a listener change without polling', async () => {
    vi.useFakeTimers();
    const { media, restore } = installMedia();
    try {
      const beacon = item('widget', { emitSound: '/sounds/beacon.ogg', emitInitialDelay: 1 });
      const items = new Map([[beacon.id, beacon]]);
      const listener = { x: 1, y: 1, z: 0 };
      const updates = createSpatialUpdates(() => runtime.updateSpatialAudio(items, listener));
      const audio = Object.assign(makeAudio(new FakeAudioContext()), { requestSpatialUpdate: updates.request });
      const runtime = new ItemEmitRuntime(audio, path => path, () => ({ range: 5, directional: false, facingDeg: 0 }));
      await runtime.sync([beacon], listener);
      await vi.advanceTimersByTimeAsync(800);
      listener.x++;
      updates.request();
      await vi.advanceTimersByTimeAsync(199);
      expect(media[0]).toHaveProperty('paused', true);
      await vi.advanceTimersByTimeAsync(1);
      expect(media[0]).toHaveProperty('paused', false);
      expect(vi.getTimerCount()).toBe(0);
    } finally {
      vi.useRealTimers();
      restore();
    }
  });

  it('accepts ordinary emitting items only when they have an enabled sound', () => {
    expect(isItemEmitPlaybackEligible(item('widget', { emitSound: '' }))).toBe(false);
    expect(isItemEmitPlaybackEligible(item('widget', { emitSound: 'off' }))).toBe(false);
    expect(isItemEmitPlaybackEligible(item('widget', { emitSound: 'sounds/beacon.ogg' }))).toBe(true);
    expect(isItemEmitPlaybackEligible(item('widget', { enabled: false, emitSound: 'sounds/beacon.ogg' }))).toBe(false);
  });

  it('uses the instance sound before the legacy global item sound field', () => {
    expect(resolveItemEmitSound(item('clock', {}, 'sounds/clock.ogg'))).toBe('sounds/clock.ogg');
    expect(resolveItemEmitSound(item('clock', { emitSound: '' }, 'sounds/clock.ogg'))).toBe('');
  });

  it('defers to a custom playback owner and fully clears disabled emitter schedules', async () => {
    const context = new FakeAudioContext();
    const audio = makeAudio(context);
    const mediaInstall = installMedia();
    try {
      const runtime = new ItemEmitRuntime(
        audio,
        (soundPath) => `/assets/${soundPath}`,
        () => ({ range: 15, directional: false, facingDeg: 0 }),
        undefined,
        (item) => item.type !== 'custom',
      );
      const custom = item('custom', { emitSound: 'sounds/legacy.ogg' }, 'sounds/legacy.ogg');
      await runtime.sync([custom], { x: 1, y: 1, z: 0 });
      expect(mediaInstall.media).toHaveLength(0);

      const emitting = item('widget', { emitSound: 'sounds/beacon.ogg', emitInitialDelay: 5 });
      await runtime.sync([emitting], { x: 1, y: 1, z: 0 });
      expect(mediaInstall.media).toHaveLength(1);
      expect((runtime as unknown as { nextEmitStartAtMs: Map<string, number> }).nextEmitStartAtMs.has(emitting.id)).toBe(true);

      await runtime.sync([{ ...emitting, params: { ...emitting.params, enabled: false } }], { x: 1, y: 1, z: 0 });
      expect(mediaInstall.media[0].pause).toHaveBeenCalledOnce();
      expect((runtime as unknown as { nextEmitStartAtMs: Map<string, number> }).nextEmitStartAtMs.has(emitting.id)).toBe(false);
      expect((runtime as unknown as { resumeStateByItemId: Map<string, unknown> }).resumeStateByItemId.has(emitting.id)).toBe(false);
    } finally {
      mediaInstall.restore();
    }
  });
});


describe('emitted sound directionality', () => {
  it.each(['standard', 'hrtf'] as const)('applies source facing and toggles live in %s mode', async (mode) => {
    const context = new FakeAudioContext();
    const mediaInstall = installMedia();
    const config = { range: 10, directional: true, facingDeg: 0 };
    const runtime = new ItemEmitRuntime(makeAudio(context), path => path, () => config);
    try {
      configureSpatialAudio(context as unknown as AudioContext, mode, 'stereo', 0);
      const emitting = item('teleporter', { emitSound: '/sounds/whirr.ogg', emitVolume: 100 });
      const items = new Map([[emitting.id, emitting]]);
      await runtime.sync([emitting], { x: 1, y: 4, z: 0 });
      const output = (runtime as unknown as { outputs: Map<string, { gain: { gain: { value: number } } }> }).outputs.get(emitting.id)!;
      const gainAt = (x: number, y: number) => {
        runtime.updateSpatialAudio(items, { x, y, z: 0 });
        return output.gain.gain.value;
      };
      const front = gainAt(1, 4);
      const side = gainAt(4, 1);
      const rear = gainAt(1, -2);
      expect(front).toBeGreaterThan(side);
      expect(side).toBeGreaterThan(rear);
      expect(rear).toBeGreaterThan(0);
      expect(gainAt(1, -4)).toBe(0);
      config.facingDeg = 180;
      expect(gainAt(1, -2)).toBeCloseTo(front);
      expect(gainAt(1, 4)).toBeCloseTo(rear);
      configureSpatialAudio(context as unknown as AudioContext, mode, 'stereo', 90);
      expect(gainAt(1, 4)).toBeCloseTo(rear);
      config.directional = false;
      expect(gainAt(1, 4)).toBeCloseTo(front);
      expect(gainAt(1, -2)).toBeCloseTo(front);
      expect(gainAt(4, 1)).toBeCloseTo(front);
    } finally {
      mediaInstall.restore();
    }
  });
});

it('keeps equal-asset ordinary emitters on independent timelines and releases the owned adapter', async () => {
  const installed = installMedia();
  const context = new FakeAudioContext();
  const runtime = new ItemEmitRuntime(makeAudio(context), path => path, () => ({ range: 10, directional: false, facingDeg: 0 }));
  try {
    const first = item('clock', { emitSound: '/sounds/clock.ogg' });
    const second = { ...first, id: 'second-clock' };
    await runtime.sync([first, second], { x: 1, y: 1, z: 0 });
    expect(installed.media).toHaveLength(2);
    (installed.media[0] as unknown as HTMLAudioElement).currentTime = 4;
    expect((installed.media[1] as unknown as HTMLAudioElement).currentTime).toBe(0);
    sourceRegistry(context as unknown as AudioContext).releaseOwner(first.id);
    expect(installed.media[0].pause).toHaveBeenCalledOnce();
    expect(installed.media[1].pause).not.toHaveBeenCalled();
    runtime.cleanupAll();
  } finally { installed.restore(); }
});
