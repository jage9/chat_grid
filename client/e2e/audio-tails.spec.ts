import { expect } from '@playwright/test';
import { test } from './grid';

type TailResult = { case: string; passed: boolean } & Record<string, unknown>;

test('mono combines both channels after listener reverb and for UI samples', async ({ page }) => {
  await page.goto('/tests/audio-tails.html');
  const results = await page.evaluate(() => (window as unknown as { runMonoChecks(): Promise<TailResult[]> }).runMonoChecks());
  expect(results).toHaveLength(2);
  for (const { case: name, passed, ...measured } of results) {
    expect.soft(passed, `${name}: ${JSON.stringify(measured)}`).toBe(true);
  }
});

// The cases live in tests/audio-tails.js so the interactive page and CI share them.
test('native Web Audio tails and cleanup', async ({ page }) => {
  const errors: string[] = [];
  page.on('pageerror', error => errors.push(error.message));
  await page.goto('/tests/audio-tails.html');
  const results = await page.evaluate(() => (window as unknown as { runAudioTailChecks(): Promise<TailResult[]> }).runAudioTailChecks());
  expect(results).toHaveLength(18);
  for (const { case: name, passed, ...measured } of results) {
    expect.soft(passed, `${name}: ${JSON.stringify(measured)}`).toBe(true);
  }
  expect(errors).toEqual([]);
});

test('navigation tones keep direction and echo without room delay', async ({ page }) => {
  await page.goto('/tests/audio-tails.html');
  const results = await page.evaluate(() => (window as unknown as { runNavigationChecks(): Promise<TailResult[]> }).runNavigationChecks());
  expect(results).toHaveLength(3);
  for (const { case: name, passed, ...measured } of results) {
    expect.soft(passed, `${name}: ${JSON.stringify(measured)}`).toBe(true);
  }
});
