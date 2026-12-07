import { expect, test } from '@playwright/test';
import { login, status, watch } from './grid';

test('settings focus, chat once on held Enter, reconnect', async ({ page }) => {
  const app = await watch(page);
  await page.goto('/');
  await page.getByRole('button', { name: 'Settings' }).click();
  await expect(page.getByLabel('Microphone (Input)')).toBeFocused();
  await page.keyboard.press('Escape');
  await expect(page.getByRole('button', { name: 'Settings' })).toBeFocused();

  await login(page);
  await page.keyboard.press('/');
  await expect(status(page)).toContainText('Chat');
  await page.keyboard.type('hi');
  await page.keyboard.down('Enter');
  await page.keyboard.down('Enter'); // auto-repeat while held
  await page.keyboard.up('Enter');
  await expect(status(page)).toContainText('hi');
  expect(app.sent('chat_submit')).toHaveLength(1);

  await page.getByRole('button', { name: 'Disconnect' }).click();
  await expect(page.locator('#gameCanvas')).toBeHidden();
  await page.getByRole('button', { name: 'Connect' }).click();
  await expect(page.locator('#gameCanvas')).toBeFocused({ timeout: 15_000 });
  expect(app.errors).toEqual([]);
});

test('touch controls share commands, layer preferences and focus with the keyboard', async ({ page }) => {
  const app = await watch(page);
  await login(page);
  await page.getByRole('button', { name: 'Settings' }).click();
  await page.getByLabel('Show touch controls').check();
  await page.getByRole('button', { name: 'Close' }).click();
  const commands = page.getByRole('dialog', { name: 'Commands' });

  await page.getByRole('button', { name: 'Commands', exact: true }).click();
  await commands.getByRole('button', { name: 'Speak coordinates' }).click();
  await expect(status(page)).toHaveText(/^-?\d+, -?\d+, -?\d+, Ground floor[.]$/);
  await expect(commands).toBeHidden();

  // A touch toggle and its keyboard shortcut change the same preference.
  await page.getByRole('button', { name: 'Commands', exact: true }).click();
  await commands.getByRole('button', { name: 'Toggle item layer' }).click();
  await expect(status(page)).toHaveText('item layer off.');
  await page.keyboard.press('Alt+1');
  await expect(page.locator('#gameCanvas')).toBeFocused();
  await page.keyboard.press('2');
  await expect(status(page)).toHaveText('item layer on.');

  const moves = app.sent('move').length;
  // The D-pad walks while pressed, like a held arrow key.
  await page.getByRole('button', { name: 'Right' }).hover();
  await page.mouse.down();
  await expect.poll(() => app.sent('move').length, { intervals: [10] }).toBeGreaterThan(moves);
  await page.mouse.up();

  await page.getByRole('button', { name: 'Chat' }).click();
  await expect(page.locator('#mobileTextInput')).toBeFocused();
  await page.getByRole('button', { name: 'Cancel' }).click();
  await expect(page.locator('#gameCanvas')).toBeFocused();
  expect(app.errors).toEqual([]);
});
