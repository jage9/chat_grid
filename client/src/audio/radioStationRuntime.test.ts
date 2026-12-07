import { sourceRegistry } from './sourceRegistry';
import { describe, expect, it, vi } from 'vitest';
import type { WorldItem } from '../state/gameState';
import { AudioEngine } from './audioEngine';
import { RadioStationRuntime } from './radioStationRuntime';
import { playbackSourceKey, resolveItemEmitSound, seekToPlaylistPlayhead } from './itemSoundSource';

function item(overrides: Partial<WorldItem> = {}): WorldItem {
  return {
    id: 'radio-1',
    type: 'radio_station',
    title: 'Radio',
    x: 0,
    y: 0,
    z: 0,
    createdBy: 'user-1',
    updatedBy: 'user-1',
    createdAt: 1,
    updatedAt: 1,
    version: 1,
    capabilities: [],
    occupiedOffsets: [{ x: 0, y: 0 }],
    params: { emitSound: 'https://example.test/stream' },
    ...overrides,
  };
}

describe('radio station subscription range', () => {
  it('includes vertical separation when deciding whether to preload a radio', async () => {
    const ensureContext = vi.fn();
    const runtime = new RadioStationRuntime(
      { ensureContext } as unknown as AudioEngine,
      () => ({ range: 10, directional: false, facingDeg: 0 }),
    );
    await runtime.sync([item()], { x: 0, y: 0, z: 16 });
    expect(ensureContext).not.toHaveBeenCalled();
    await runtime.sync([item()], { x: 0, y: 0, z: 14 });
    expect(ensureContext).toHaveBeenCalledOnce();
  });

  it('uses the selected library entry and accounts for elapsed time before entering range', () => {
    const selected = item({
      id: 'playlist-radio',
      params: { emitSound: 'sound:stations' },
      soundPlayback: {
        kind: 'playlist', entryKind: 'recording', url: 'https://example.test/track',
        duration: 12, elapsedMs: 2_000, sequence: 4,
      },
      soundPlaybackReceivedAt: performance.now() - 5_000,
    });
    expect(resolveItemEmitSound(selected)).toBe('https://example.test/track');
    const media = Object.assign(new EventTarget(), { currentTime: 0, readyState: 1, duration: 12 }) as unknown as HTMLAudioElement;
    const detach = seekToPlaylistPlayhead(media, selected);
    expect(media.currentTime).toBeCloseTo(7, 1);
    media.currentTime = 5;
    media.dispatchEvent(new Event('playing'));
    expect(media.currentTime).toBeCloseTo(7, 1);
    detach();
    const updated = { ...selected, soundPlayback: { ...selected.soundPlayback!, sequence: 5 } };
    expect(playbackSourceKey(updated, 'track')).not.toBe(playbackSourceKey(selected, 'track'));
  });

  it('offers Retry after a stalled station and releases the listener when muted', async () => {
    vi.useFakeTimers();
    vi.stubGlobal('window', { setTimeout, clearTimeout, location: { origin: 'https://grid.example' } });
    const media = Object.assign(new EventTarget(), {
      paused: true, ended: false, src: '', pause: vi.fn(), load: vi.fn(), play: vi.fn(),
    });
    media.pause.mockImplementation(() => { media.paused = true; });
    media.play.mockImplementation(async () => { media.paused = false; });
    vi.stubGlobal('Audio', vi.fn(function () { return media; }));
    const graphNode = (fields: object = {}) => Object.assign(fields, {
      connect: vi.fn().mockReturnThis(), disconnect: vi.fn(),
    });
    const context = {
      currentTime: 0,
      destination: {},
      createMediaElementSource: () => graphNode(),
      createGain: () => graphNode({ gain: { value: 0 } }),
      createBiquadFilter: () => graphNode({ frequency: { value: 0 } }),
      createPanner: () => graphNode({
        context,
        positionX: { setTargetAtTime: vi.fn() },
        positionY: { setTargetAtTime: vi.fn() },
        positionZ: { setTargetAtTime: vi.fn() },
      }),
    };
    const runtime = new RadioStationRuntime(
      {
        context, ensureContext: vi.fn(async () => {}), getOutputDestinationNode: () => null,
      } as unknown as AudioEngine,
      () => ({ range: 10, directional: false, facingDeg: 0 }),
    );
    try {
      const radio = item();
      const listener = { x: 0, y: 0, z: 0 };
      await runtime.sync([radio, { ...radio, id: 'twin-radio' }], listener);
      expect(Audio).toHaveBeenCalledOnce();
      await vi.advanceTimersByTimeAsync(1);
      expect(media.play).toHaveBeenCalledOnce();
      media.dispatchEvent(new Event('waiting'));
      await vi.advanceTimersByTimeAsync(15_000);
      expect(runtime.canRetry(radio.id)).toBe(true);
      runtime.retry(radio.id);
      await vi.advanceTimersByTimeAsync(1);
      expect(media.play).toHaveBeenCalledTimes(2);
      expect(runtime.canRetry(radio.id)).toBe(false);
      const pauses = media.pause.mock.calls.length;
      sourceRegistry(context as unknown as AudioContext).releaseOwner(radio.id);
      expect(media.pause.mock.calls.length).toBe(pauses);
      await runtime.setLayerEnabled(false, [radio], listener);
      expect(media.src).toBe('');
      media.dispatchEvent(new Event('waiting'));
      expect(vi.getTimerCount()).toBe(0);
    } finally {
      runtime.cleanupAll();
      vi.unstubAllGlobals();
      vi.useRealTimers();
    }
  });
});
