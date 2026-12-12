import { expect } from '@playwright/test';
import { test } from './grid';

test('turning toward a northeast sound in HRTF centers it promptly and smoothly', async ({ page }) => {
  await page.goto('/tests/audio-tails.html');
  const balance = await page.evaluate(async () => {
    const root = '/src/audio';
    const { createSourceRenderer, sourceRendererInput, renderSource, disconnectSourceRenderer }:
      typeof import('../src/audio/sourceRenderer') = await import(`${root}/sourceRenderer.ts`);
    const { resolveSpatialMix, configureSpatialAudio }:
      typeof import('../src/audio/spatial') = await import(`${root}/spatial.ts`);
    const rate = 48000;
    const offline = new OfflineAudioContext(2, rate, rate);
    const context = offline as unknown as AudioContext;
    configureSpatialAudio(context, 'hrtf', 'stereo', 0);
    const renderer = createSourceRenderer(context, context.destination);
    const tone = context.createOscillator();
    tone.frequency.value = 1000;
    tone.connect(sourceRendererInput(renderer.gain));
    const refresh = () => renderSource(renderer, context,
      resolveSpatialMix({ dx: 1, dy: 1, range: 20 }), { gain: 1, lowpassHz: 20000 });
    refresh();
    tone.start();
    const turn = offline.suspend(0.6);
    const rendering = offline.startRendering();
    await turn;
    configureSpatialAudio(context, 'hrtf', 'stereo', 45);
    // The same spatial pass refreshes voice positions after applying the new heading.
    refresh();
    await offline.resume();
    const rendered = await rendering;
    disconnectSourceRenderer(renderer);
    function balanceDb(start: number) {
      const power = (channel: number) => {
        const samples = rendered.getChannelData(channel);
        let sum = 0;
        for (let i = Math.round(start * rate); i < Math.round((start + 0.01) * rate); i++) sum += samples[i] ** 2;
        return sum;
      };
      return 10 * Math.log10(power(1) / power(0));
    }
    return { before: balanceDb(0.59), during: balanceDb(0.65), after: balanceDb(0.7) };
  });
  expect(balance.before).toBeGreaterThan(5);
  expect(balance.during).toBeGreaterThan(1);
  expect(balance.during).toBeLessThan(balance.before);
  expect(Math.abs(balance.after)).toBeLessThan(1);
});
