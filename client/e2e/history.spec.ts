import { expect } from '@playwright/test';
import { login, status, test, watch } from './grid';

test('optional history preserves menu context and focus on desktop and mobile', async ({ page }) => {
  const app = await watch(page);
  await login(page, 'helper');
  await page.keyboard.press('c');
  await expect(status(page)).toHaveText(/^-?\d+, -?\d+, -?\d+, .+[.]$/);

  const historyButton = page.getByRole('button', { name: 'History', exact: true });
  const dialog = page.getByRole('dialog', { name: 'Message history' });
  for (const width of [1280, 390]) {
    await page.setViewportSize({ width, height: 844 });
    await page.keyboard.press('Alt+1');
    await page.keyboard.press('Shift+Period');
    await page.keyboard.press('Shift+W');
    await expect(status(page)).toHaveText('World Builder. Walls.');
    const before = await app.spoken();
    const messages = await page.locator('#chatLog li > span').allTextContents();
    await historyButton.click();
    await expect(dialog).toBeVisible();
    await expect(dialog.getByRole('button', { name: 'Close', exact: true })).toBeFocused();
    await expect(dialog.getByLabel('Message buffer')).toHaveValue('All');
    await expect(dialog.locator('li > span')).toHaveText(messages);
    await expect(dialog.getByRole('button', { name: 'Older messages', exact: true })).toBeDisabled();
    await expect(dialog.getByRole('button', { name: 'Newer messages', exact: true })).toBeDisabled();
    await expect(dialog.getByLabel('History position')).toContainText('All. Messages');
    await expect(dialog.locator('time')).toHaveCount(messages.length);
    expect(await dialog.evaluate(element => element.scrollWidth <= element.clientWidth)).toBe(true);

    await dialog.getByLabel('Message buffer').selectOption('System');
    await expect(dialog.getByLabel('Message buffer')).toHaveValue('System');
    await page.keyboard.press('Escape');
    await expect(dialog).toBeHidden();
    await expect(historyButton).toBeFocused();
    await expect(page.locator('.message-history-category')).toHaveText('System');
    await expect(page.locator('#chatLog time')).toHaveCount(0);
    await expect(page.locator('#chatLog li > span')).toHaveText(messages);
    expect(await app.spoken()).toEqual(before);

    // Returning to the grid resumes the same selected menu row.
    await page.keyboard.press('Alt+1');
    await page.keyboard.press('Shift+BracketLeft');
    await expect(page.locator('.message-history-category')).toHaveText('All');
    await page.keyboard.press('Enter');
    await expect(status(page)).toContainText('Walls');
    await page.keyboard.press('Escape');
    await page.keyboard.press('Escape');
  }
  expect(app.errors).toEqual([]);
});
