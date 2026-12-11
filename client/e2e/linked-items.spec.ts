import { expect } from '@playwright/test';
import { chatLine, login, position, pressUntil, status, test, walkTo, watch } from './grid';

test('the item menu makes a linked copy and edits its shared title', async ({ page }) => {
  const app = await watch(page);
  await login(page, 'helper');
  const start = position(app);
  await walkTo(page, app, { x: 7, y: 2 });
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
  await expect(status(page)).toHaveText(/^\d+ items?\./);
  await pressUntil(page, 'w', /^widget, here/);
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
    .map(item => item.id));
  await expect.poll(() => updatedIds().size).toBe(2);

  await page.keyboard.press('Escape');
  for (const removed of [1, 2]) {
    await page.keyboard.press('z');
    if (removed === 1) {
      await expect(status(page)).toHaveText('Select item. Shared ticket.');
      await page.keyboard.press('Enter');
    }
    await expect(status(page)).toContainText('Items.');
    await pressUntil(page, 'd', 'Delete item');
    await page.keyboard.press('Enter');
    await expect(status(page)).toHaveText('Delete Shared ticket? No.');
    await page.keyboard.press('ArrowDown');
    await expect(status(page)).toHaveText('Yes');
    await page.keyboard.press('Enter');
    await expect.poll(() => app.received('item_remove').filter(packet => updatedIds().has(String(packet.itemId))).length).toBe(removed);
    await expect.poll(() => app.received('item_interaction_result')
      .filter(packet => packet.message === 'You deleted Shared ticket (widget).').length).toBe(removed);
    await expect(chatLine(page)).toHaveText('You deleted Shared ticket (widget).');
  }
  await walkTo(page, app, start);
  expect(app.errors).toEqual([]);
});
