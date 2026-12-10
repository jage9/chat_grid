import { expect } from '@playwright/test';
import { test } from './grid';

type TailResult = { case: string; passed: boolean } & Record<string, unknown>;

// The cases live in tests/audio-tails.js so the interactive page and CI share them.
test('native Web Audio tails and cleanup', async ({ page }) => {
  const errors: string[] = [];
  page.on('pageerror', error => errors.push(error.message));
  await page.goto('/tests/audio-tails.html');
  const results = await page.evaluate(() => (window as unknown as { runAudioTailChecks(): Promise<TailResult[]> }).runAudioTailChecks());
  expect(results).toHaveLength(16);
  for (const { case: name, passed, ...measured } of results) {
    expect.soft(passed, `${name}: ${JSON.stringify(measured)}`).toBe(true);
  }
  expect(errors).toEqual([]);
});
