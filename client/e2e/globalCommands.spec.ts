import { expect } from '@playwright/test';
import { chatLine, login, status, watch, test } from './grid';

test('review and master volume preserve open menus while punctuation stays literal in chat', async ({ page }) => {
  const app = await watch(page);
  // The settings scenario demotes tester in this shared browser-test world.
  await login(page, 'helper');
  const canvas = page.locator('#gameCanvas');
  await page.keyboard.press('/');
  await expect(status(page)).toContainText('Chat');
  const prompt = await status(page).innerText();
  await page.keyboard.type('Literal ,.[ ]=- punctuation');
  await page.keyboard.press('Enter');
  await expect.poll(() => app.sent('chat_submit').length).toBe(1);
  expect(app.sent('chat_submit')[0]).toMatchObject({ message: 'Literal ,.[ ]=- punctuation' });
  await expect(chatLine(page)).toContainText('Literal ,.[ ]=- punctuation');
  const messages = page.locator('#chatLog li > span');
  const recorded = await messages.allTextContents();
  expect(recorded).not.toContain(prompt);

  await page.keyboard.press('Shift+W');
  await expect(status(page)).toHaveText('World Builder. Walls.');
  await page.keyboard.press('-');
  await expect(status(page)).toHaveText(/^Master volume \d+$/);
  const lowerVolume = Number((await status(page).textContent())!.match(/\d+/)![0]);
  await page.keyboard.press('=');
  await expect(status(page)).toHaveText(`Master volume ${lowerVolume + 5}`);
  await page.keyboard.press('Shift+BracketRight');
  await expect(page.locator('.message-history-category')).toHaveText('System');
  await page.keyboard.press('Shift+BracketLeft');
  await expect(page.locator('.message-history-category')).toHaveText('All');
  await page.keyboard.press('Shift+Comma');
  await expect(page.locator('#chatLog li[aria-current="true"]')).toHaveCount(1);
  await expect(canvas).toBeFocused();
  // Enter still activates the builder's selected category after global commands.
  await page.keyboard.press('Enter');
  await expect(status(page)).toContainText('Walls');
  await page.keyboard.press('Escape');
  await page.keyboard.press('Escape');

  await page.keyboard.press('Shift+A');
  await expect(status(page)).toContainText('Add item');
  await page.keyboard.press('NumpadSubtract');
  await expect(status(page)).toHaveText(`Master volume ${lowerVolume}`);
  await page.keyboard.press('NumpadAdd');
  await expect(status(page)).toHaveText(`Master volume ${lowerVolume + 5}`);
  await page.keyboard.press('Escape');
  await expect(status(page)).toHaveText('Cancelled.');
  await page.keyboard.press('Shift+Period');
  await expect(messages).toHaveText(recorded);
  expect(app.errors).toEqual([]);
});
