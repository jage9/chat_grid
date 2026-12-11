import { expect } from '@playwright/test';
import { login, pressUntil, status, test, watch } from './grid';

test('opens and confirms the exact checkpoint the grid previewed', async ({ page }) => {
  const app = await watch(page);
  await login(page, 'helper');
  await page.keyboard.press('Shift+W');
  await pressUntil(page, 'w', 'World checkpoints');
  await page.keyboard.press('Enter');
  await expect(status(page)).toContainText('Save checkpoint');
  await page.keyboard.press('Enter');
  await expect(status(page)).toContainText('Checkpoint label');
  await page.keyboard.type('Browser review');
  await page.keyboard.press('Enter');
  await expect(status(page)).toHaveText('Checkpoint saved.');

  await pressUntil(page, 'b', 'Browse checkpoints');
  await page.keyboard.press('Enter');
  await expect(status(page)).toContainText('Browser review');
  await page.keyboard.press('Enter');
  await expect.poll(() => app.received('checkpoint_result').at(-1)?.action).toBe('preview');
  const result = app.received('checkpoint_result').at(-1)!;
  const preview = result.preview as { restoreAction: { executor: { action: unknown } } };
  await pressUntil(page, 'r', 'Restore this checkpoint');
  await page.keyboard.press('Enter');
  await expect(status(page)).toContainText('Restore Browser review for everyone?');
  await page.keyboard.press('ArrowDown');
  await page.keyboard.press('Enter');
  await expect.poll(() => app.sent('checkpoint_action').at(-1)).toMatchObject({ intent: preview.restoreAction.executor.action });
  const restore = app.sent('checkpoint_action').at(-1)!;
  await expect.poll(() => app.received('checkpoint_result').find(packet => packet.requestId === restore.requestId))
    .toMatchObject({ ok: true, action: 'restore' });
  expect(app.errors).toEqual([]);
});
