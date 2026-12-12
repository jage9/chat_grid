import { afterEach, expect, it, vi } from 'vitest';
import { createSpatialUpdates } from './spatialUpdates';
import { WorldAcousticStore } from './worldAcoustics';

afterEach(() => { vi.useRealTimers(); });

it('samples opening doors between packets, settles at full gain and stops on disconnect', async () => {
  vi.useFakeTimers();
  const gains: number[] = [];
  const updates = createSpatialUpdates(() => { gains.push(store.mix('sound:door').gain); });
  const store = new WorldAcousticStore(() => performance.now(), updates.interpolate);
  const open = () => {
    store.apply({ type: 'world_acoustics', reset: false, removedIds: [], upserts: [{
      id: 'sound:door', x: 1, y: 0, z: 0, acousticZoneId: 'floor:0', gain: 1, lowpassHz: 20_000,
      barriers: [{ strength: 1, soundTransmission: 0, occlusionLowpassHz: 800,
        phase: { id: 1, state: 'opening', durationMs: 1000, elapsedMs: 0 } }],
    }] });
    updates.request();
  };
  open();
  updates.request();
  await vi.advanceTimersByTimeAsync(0);
  expect(gains).toEqual([0]);
  await vi.advanceTimersByTimeAsync(500);
  expect(gains.at(-1)).toBeCloseTo(.5, 1);
  await vi.advanceTimersByTimeAsync(550);
  expect(gains.at(-1)).toBe(1);
  expect(vi.getTimerCount()).toBe(0);

  open();
  await vi.advanceTimersByTimeAsync(50);
  const before = gains.slice();
  updates.request();
  updates.cancel();
  await vi.advanceTimersByTimeAsync(1000);
  expect(gains).toEqual(before);
});
