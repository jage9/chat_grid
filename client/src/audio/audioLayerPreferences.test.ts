import { expect, it, vi } from 'vitest';
import { createAudioLayerPreferences } from './audioLayerPreferences';
import type { AudioLayerState } from '../types/audio';

const defaults: AudioLayerState = { voice: true, item: true, media: true, world: true, navigation: true };

it('coalesces queued changes and lets only the latest snapshot continue after a delayed stage', async () => {
  let finishFirst!: () => void;
  const delay = new Promise<void>(resolve => { finishFirst = resolve; });
  const continued = vi.fn(), saveAudioLayers = vi.fn();
  const apply = vi.fn(async (snapshot: Readonly<AudioLayerState>, isCurrent: () => boolean) => {
    if (snapshot.world) await delay;
    if (isCurrent()) continued(snapshot);
  });
  const preferences = createAudioLayerPreferences({
    settings: { loadAudioLayers: () => ({ ...defaults }), saveAudioLayers }, apply,
  });
  const first = preferences.apply();
  await Promise.resolve();
  expect(apply.mock.calls.at(-1)![0]).toEqual(defaults);
  expect(preferences.toggle('voice')).toBe(false);
  expect(preferences.apply()).toBe(first);
  expect(preferences.toggle('world')).toBe(false);
  expect(preferences.apply()).toBe(first);
  expect(preferences.isEnabled('voice')).toBe(false);
  expect(preferences.isEnabled('ui')).toBe(true);
  expect(apply.mock.calls[0][1]()).toBe(false);

  finishFirst();
  await first;
  const latest = { ...defaults, voice: false, world: false };
  expect(apply).toHaveBeenCalledTimes(2);
  expect(apply.mock.calls[0][1]()).toBe(false);
  expect(continued).toHaveBeenCalledExactlyOnceWith(latest);
  expect(saveAudioLayers).toHaveBeenLastCalledWith(latest);
});

it('allows a later preference application to recover after a failed playback update', async () => {
  const apply = vi.fn<(snapshot: Readonly<AudioLayerState>) => Promise<void>>()
    .mockRejectedValueOnce(new Error('Playback update failed.'))
    .mockResolvedValueOnce();
  const preferences = createAudioLayerPreferences({
    settings: { loadAudioLayers: () => ({ ...defaults }), saveAudioLayers: vi.fn() }, apply,
  });
  await expect(preferences.apply()).rejects.toThrow('Playback update failed.');
  preferences.toggle('media');
  await expect(preferences.apply()).resolves.toBeUndefined();
  expect(apply.mock.calls.at(-1)![0].media).toBe(false);
});
