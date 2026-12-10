import { expect, test } from '@playwright/test';
import { login, status, watch } from './grid';

test('R reads the nearest landmark, Shift+R lists them and Edit opens World Builder on one', async ({ page }) => {
  const app = await watch(page);
  // The editor test demotes tester earlier in the run, so the other admin builds.
  await login(page, 'helper');

  // The default world's ground platform is under the player.
  await page.keyboard.press('r');
  await expect(status(page)).toHaveText(/, platform, here, /);
  expect(app.sent('world_readout').at(-1)).toMatchObject({ kind: 'landmarks' });

  await page.keyboard.press('Shift+R');
  await expect(status(page)).toHaveText(/^\d+ landmarks?\. .*, platform, here, /);
  const [first] = app.received('world_readout_result').at(-1)!.entries as { id: string; label: string; editable: boolean }[];
  expect(first.editable).toBe(true);

  // The context menu offers Edit, which opens that platform's own editor; Escape returns to its list.
  await page.keyboard.press('Shift+F10');
  await expect(status(page)).toContainText('Edit');
  await page.keyboard.press('Enter');
  await expect(status(page)).toContainText(`${first.label}. `);
  expect(app.sent('world_readout').at(-1)).toMatchObject({ kind: 'landmarks' });
  await page.keyboard.press('Escape');
  await expect(status(page)).toContainText(`Platforms. ${first.label}`);
  for (let i = 0; i < 2; i++) await page.keyboard.press('Escape');
  await expect(page.locator('#gameCanvas')).toBeFocused();
});
