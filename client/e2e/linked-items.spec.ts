import { expect } from '@playwright/test';
import { chatLine, login, pressUntil, status, step, test, watch } from './grid';

test('the item menu makes a linked copy and edits its shared title', async ({ page }) => {
  const app = await watch(page);
  await login(page, 'helper');
  await step(page, app, 'ArrowRight');
  await step(page, app, 'ArrowRight');
  await page.keyboard.press('Shift+A');
  await expect(status(page)).toContainText('Add item.');
  await pressUntil(page, 'w', 'widget.');
  await page.keyboard.press('Enter');
  await expect(chatLine(page)).toHaveText(/^You placed widget \(widget\) at /);

  await page.keyboard.press('z');
  await expect(status(page)).toContainText('Items.');
  await pressUntil(page, 'd', 'Duplicate linked here');
  await page.keyboard.press('Enter');
  await expect(chatLine(page)).toHaveText('You placed a linked copy of widget here.');

  await page.keyboard.press('Escape');
  await page.keyboard.press('Shift+I');
  await expect(status(page)).toContainText('widget');
  await page.keyboard.press('Shift+F10');
  await expect(status(page)).toContainText('Item actions.');
  await pressUntil(page, 'e', 'Edit shared definition');
  await page.keyboard.press('Enter');
  await expect(status(page)).toHaveText(/^title[: ,]+widget[.]?$/i);
  await page.keyboard.press('Enter');
  await page.keyboard.press('Control+A');
  await page.keyboard.type('Shared ticket');
  await page.keyboard.press('Enter');

  const updatedIds = () => new Set(app.received('item_upsert')
    .map(packet => packet.item as { id: string; title: string })
    .filter(item => item.title === 'Shared ticket')
    .map(item => item.id)).size;
  await expect.poll(updatedIds).toBe(2);
  expect(app.errors).toEqual([]);
});
