import { expect } from '@playwright/test';
import { login, status, watch, test } from './grid';

test('R reads the nearest landmark, Shift+R lists them and Edit opens World Builder on one', async ({ page }) => {
  const app = await watch(page);
  // The editor test demotes tester earlier in the run, so the other admin builds.
  await login(page, 'helper');

  // R uses the grid's eligible nearest landmark. A containing platform stays
  // in the complete list, but cannot be the single-landmark announcement.
  const before = await status(page).textContent();
  const replies = app.received('world_readout_result').length;
  await page.keyboard.press('r');
  await expect.poll(() => app.received('world_readout_result').length).toBeGreaterThan(replies);
  const located = app.received('world_readout_result').at(-1)!;
  expect(located.text).not.toMatch(/, platform, here, /);
  await expect(status(page)).toHaveText(located.text ? String(located.text) : before!);
  expect(app.sent('world_readout').at(-1)).toMatchObject({ kind: 'landmarks' });

  await page.keyboard.press('Shift+R');
  await expect(status(page)).toHaveText(/^\d+ landmarks?\. .*, platform, here, /);
  const [first] = app.received('world_readout_result').at(-1)!.entries as { id: string; label: string; actions: Array<{ label: string }> }[];
  expect(first.actions).toEqual([expect.objectContaining({ label: 'Edit' })]);

  // The context menu offers Edit, which opens that platform's own editor; Escape returns to its list.
  await page.keyboard.press('Shift+F10');
  await expect(status(page)).toContainText('Edit');
  await page.keyboard.press('Enter');
  await expect.poll(() => app.sent('context_action').at(-1)).toMatchObject({
    targetKind: 'builder', targetId: first.id, action: { id: 'builder.open' },
  });
  await expect(status(page)).toContainText(`${first.label}. `);
  expect(app.sent('world_readout').at(-1)).toMatchObject({ kind: 'landmarks' });
  await page.keyboard.press('Escape');
  await expect(status(page)).toContainText(`Platforms. ${first.label}`);
  for (let i = 0; i < 2; i++) await page.keyboard.press('Escape');
  await expect(page.locator('#gameCanvas')).toBeFocused();
});
