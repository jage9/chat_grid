import { expect } from '@playwright/test';
import { chatLine, deleteItem, login, pressUntil, status, test, watch } from './grid';

test('Contents moves an existing item out of the world and returns it with the same ID', async ({ page }) => {
  const app = await watch(page);
  await login(page, 'helper');
  for (const [letter, type] of [['c', 'clock'], ['w', 'widget']]) {
    await page.keyboard.press('Shift+A');
    await expect(status(page)).toContainText('Add item.');
    await pressUntil(page, letter, `${type}.`);
    await page.keyboard.press('Enter');
    await expect(chatLine(page)).toHaveText(new RegExp(`^You placed .+ [(]${type}[)]`));
  }
  const widgetId = app.received('item_action_result').find(packet => packet.action === 'add'
    && String(packet.message).startsWith('You placed widget'))?.itemId;
  expect(widgetId).toBeTruthy();

  await page.keyboard.press('z');
  await expect(status(page)).toContainText('Select item.');
  await pressUntil(page, 'c', /^clock/);
  await page.keyboard.press('Enter');
  await expect(status(page)).toContainText('Items.');
  await pressUntil(page, 'c', 'Contents');
  await page.keyboard.press('Enter');
  await expect(status(page)).toContainText('Contents of clock.');
  await pressUntil(page, 'm', 'Move existing item inside');
  await page.keyboard.press('Enter');
  await expect(status(page)).toContainText('Move existing item inside. widget.');
  await page.keyboard.press('Enter');
  await expect(status(page)).toHaveText('Moved widget inside.');
  expect(app.received('item_remove').at(-1)?.itemId).toBe(widgetId);

  await page.keyboard.press('Escape');
  await page.keyboard.press('Shift+D');
  await expect(chatLine(page)).toHaveText('Picked up clock.');
  await page.keyboard.press('Shift+D');
  await expect(chatLine(page)).toContainText('Dropped clock');
  await page.keyboard.press('z');
  await expect(status(page)).toContainText('Items.');
  await pressUntil(page, 'c', 'Contents');
  await page.keyboard.press('Enter');
  await expect(status(page)).toContainText('Contents of clock.');

  await pressUntil(page, 'w', 'widget');
  await page.keyboard.press('Enter');
  await expect(status(page)).toHaveText('widget. Edit item.');

  await pressUntil(page, 's', 'Stock, Unlimited');
  await page.keyboard.press('Enter');
  await expect(status(page)).toContainText('Edit Stock');
  await page.keyboard.press('Control+A');
  await page.keyboard.type('-1');
  await page.keyboard.press('Enter');
  await expect(status(page)).toHaveText('Enter Unlimited or a whole nonnegative number.');
  await page.keyboard.press('Control+A');
  await page.keyboard.type('0');
  await page.keyboard.press('Enter');
  await expect(status(page)).toHaveText('0');
  await pressUntil(page, 's', 'Stock, 0');
  await page.keyboard.press('Enter');
  await expect(status(page)).toContainText('Edit Stock');
  await page.keyboard.press('Control+A');
  await page.keyboard.type('8');
  await page.keyboard.press('Enter');
  await expect(status(page)).toHaveText('8');
  await pressUntil(page, 's', 'Stock, 8');

  await pressUntil(page, 'c', 'Contents');
  await page.keyboard.press('Enter');
  await expect(status(page)).toContainText('Contents of widget.');
  await page.keyboard.press('Escape');
  await expect(status(page)).toContainText('Contents of clock.');
  await pressUntil(page, 'w', 'widget');
  await page.keyboard.press('Enter');
  await expect(status(page)).toHaveText('widget. Contents.');
  await pressUntil(page, 'r', 'Remove from container');
  await page.keyboard.press('Enter');
  await expect(status(page)).toContainText('Remove from container.');
  await pressUntil(page, 'y', 'Your inventory');
  await page.keyboard.press('Enter');
  await expect(status(page)).toHaveText('Removed widget from the container.');
  expect(app.received('item_upsert').at(-1)?.item).toMatchObject({ id: widgetId });

  await page.keyboard.press('Escape');
  await deleteItem(page, 'clock');
  await page.keyboard.press('Shift+D');
  await expect(chatLine(page)).toContainText('Dropped widget');
  await deleteItem(page, 'widget');
  expect(app.errors).toEqual([]);
});
