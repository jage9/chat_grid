import { expect, type Page } from '@playwright/test';
import { chatLine, deleteItem, login, pressUntil, status, step, watch, type Watched, test } from './grid';

async function addItem(page: Page, letter: string, type: string) {
  await page.keyboard.press('Shift+A');
  await expect(status(page)).toContainText('Add item.');
  await pressUntil(page, letter, `${type}.`);
  await page.keyboard.press('Enter');
  await expect(chatLine(page)).toHaveText(new RegExp(`^You placed .+ [(]${type}[)]`));
}

async function pickUp(page: Page, app: Watched, type: string) {
  const before = app.sent('item_pickup').length;
  await page.keyboard.press('Shift+D');
  // With something already held, Shift+D asks which item.
  await expect.poll(async () => app.sent('item_pickup').length > before || /^Select/.test(await status(page).innerText())).toBe(true);
  if (app.sent('item_pickup').length === before) {
    await pressUntil(page, 'ArrowDown', `Pick up ${type}`);
    await page.keyboard.press('Enter');
  }
  await expect.poll(app.spoken).toContain(`Picked up ${type}.`);
}

test('H lists held items, opens their actions, and Z leaves them out', async ({ browser }) => {
  const page = await browser.newPage();
  const app = await watch(page);
  await login(page);
  // A square of its own, so only these items are here.
  await step(page, app, 'ArrowRight');
  await step(page, app, 'ArrowRight');
  await page.keyboard.press('h');
  await expect.poll(app.spoken).toContain('You are holding nothing.');

  await addItem(page, 'w', 'widget');
  await pickUp(page, app, 'widget');
  expect(app.received('world_sound').filter(packet => packet.sound === '/sounds/item_pickup.ogg'))
    .toEqual([expect.objectContaining({ actorId: app.received('welcome').at(-1)?.id, localFeedback: true })]);
  await addItem(page, 'c', 'clock');
  await pickUp(page, app, 'clock');

  await page.keyboard.press('h');
  const last = async () => (await app.spoken()).at(-1);
  await expect.poll(last).toBe('Holding 2 items. widget.');
  await page.keyboard.press('ArrowDown');
  await expect.poll(last).toBe('clock');
  // Enter opens the held item's own actions; Drop takes it out of the list.
  await page.keyboard.press('Enter');
  await expect(status(page)).toHaveText(/^Item actions/);
  await pressUntil(page, 'd', /^Drop/);
  await page.keyboard.press('Enter');
  await expect.poll(async () => (await app.spoken()).some(line => line.startsWith('Dropped clock'))).toBe(true);
  await expect.poll(() => app.sent('item_drop').at(-1)?.itemId).toBeTruthy();
  await page.keyboard.press('ArrowDown');
  await expect.poll(last).toBe('widget');
  await page.keyboard.press('Escape');
  await expect.poll(last).toBe('Exit inventory.');

  // Z manages only the clock on the ground, not the held widget: deleting through it deletes the clock.
  await deleteItem(page, 'clock');
  await page.keyboard.press('o');
  await expect(status(page)).toHaveText('No editable item here.');
  await page.keyboard.press('Shift+O');
  await expect(status(page)).toHaveText('No item to inspect.');
  await page.keyboard.press('h');
  await expect.poll(last).toBe('Holding 1 item. widget.');
  await page.keyboard.press('Enter');
  await expect.poll(last).toMatch(/^Item actions/);
  await pressUntil(page, 'i', 'Inspect');
  await page.keyboard.press('Enter');
  await expect(status(page)).toHaveText('Type: widget');
  await page.keyboard.press('Escape');
  await page.keyboard.press('h');
  await expect.poll(last).toBe('Holding 1 item. widget.');
  await page.keyboard.press('Enter');
  await expect.poll(last).toMatch(/^Item actions/);
  await pressUntil(page, 'd', /^Delete/);
  await page.keyboard.press('Enter');
  await expect.poll(last).toMatch(/^Delete .+[?]/);
  await page.keyboard.press('ArrowDown');
  await expect.poll(last).toBe('Yes');
  await page.keyboard.press('Enter');
  await expect(chatLine(page)).toHaveText(/^You deleted widget/);
  await step(page, app, 'ArrowLeft');
  await step(page, app, 'ArrowLeft');
  expect(app.errors).toEqual([]);
});

test('Enter and Shift+Enter use items on the square while H can use held items', async ({ page }) => {
  const app = await watch(page);
  await login(page, 'helper');
  await step(page, app, 'ArrowRight');
  await step(page, app, 'ArrowRight');
  await addItem(page, 'w', 'whiteboard');
  const itemId = app.received('item_action_result').at(-1)?.itemId;
  expect(itemId).toBeTruthy();

  await page.keyboard.press('Shift+I');
  await expect(status(page)).toHaveText(/^\d+ items?\./);
  await pressUntil(page, 'w', /^whiteboard, here/);
  await page.keyboard.press('Shift+F10');
  await expect(status(page)).toHaveText('Item actions. Use.');
  await page.keyboard.press('ArrowDown');
  await expect(status(page)).toHaveText('Secondary action');
  await page.keyboard.press('Escape');
  await page.keyboard.press('Escape');

  await page.keyboard.press('Enter');
  await expect(status(page)).toContainText('Add message');
  expect(app.sent('item_use').at(-1)?.itemId).toBe(itemId);
  await page.keyboard.press('Escape');
  await page.keyboard.press('Shift+Enter');
  await expect(status(page)).toContainText('Whiteboard message');
  expect(app.sent('item_secondary_use').at(-1)?.itemId).toBe(itemId);
  await page.keyboard.press('Escape');
  await expect(status(page)).toContainText('Add message');
  await page.keyboard.press('Escape');
  await pickUp(page, app, 'whiteboard');

  await page.keyboard.press('Enter');
  await expect(status(page)).toHaveText('No usable items here.');
  await page.keyboard.press('Shift+Enter');
  await expect(status(page)).toHaveText('No secondary action available.');
  expect(app.sent('item_use')).toHaveLength(1);
  expect(app.sent('item_secondary_use')).toHaveLength(1);

  await page.keyboard.press('h');
  await expect(status(page)).toHaveText('Holding 1 item. whiteboard.');
  await page.keyboard.press('Enter');
  await expect(status(page)).toHaveText('Item actions. Use.');
  await page.keyboard.press('ArrowDown');
  await expect(status(page)).toHaveText('Secondary action');
  await page.keyboard.press('Enter');
  await expect(status(page)).toContainText('Whiteboard message');
  expect(app.sent('item_secondary_use')).toHaveLength(2);
  expect(app.sent('item_secondary_use').at(-1)?.itemId).toBe(itemId);
  await page.keyboard.press('Escape');
  await expect(status(page)).toContainText('Add message');
  await page.keyboard.press('Escape');
  await page.keyboard.press('h');
  await expect(status(page)).toHaveText('Holding 1 item. whiteboard.');
  await page.keyboard.press('Enter');
  await expect(status(page)).toHaveText('Item actions. Use.');
  await page.keyboard.press('Enter');
  await expect(status(page)).toContainText('Add message');
  expect(app.sent('item_use')).toHaveLength(2);
  expect(app.sent('item_use').at(-1)?.itemId).toBe(itemId);
  await page.keyboard.press('Escape');
  await page.keyboard.press('Shift+D');
  await expect(chatLine(page)).toContainText('Dropped whiteboard');
  await deleteItem(page, 'whiteboard');
  await step(page, app, 'ArrowLeft');
  await step(page, app, 'ArrowLeft');
  expect(app.errors).toEqual([]);
});

test('an unfamiliar server action works from Z and the item list context', async ({ page }) => {
  const app = await watch(page);
  await login(page, 'helper');
  await step(page, app, 'ArrowRight');
  await step(page, app, 'ArrowRight');
  await addItem(page, 'w', 'whiteboard');

  await page.keyboard.press('z');
  await expect(status(page)).toContainText('Items.');
  await pressUntil(page, 'r', 'Read messages');
  await page.keyboard.press('Enter');
  await expect(status(page)).toContainText('Add message');
  await page.keyboard.press('Enter');
  await expect(status(page)).toContainText('Whiteboard message');
  await page.keyboard.type('Message from the server menu');
  await page.keyboard.press('Enter');
  await expect(status(page)).toHaveText('Message added.');
  expect(app.sent('item_interaction').at(-1)).toMatchObject({ action: { id: 'add' }, value: 'Message from the server menu' });
  await page.keyboard.press('Escape');

  await page.keyboard.press('Shift+I');
  await expect(status(page)).toContainText('whiteboard');
  await page.keyboard.press('Shift+F10');
  await expect(status(page)).toContainText('Item actions');
  await pressUntil(page, 'r', 'Read messages');
  await page.keyboard.press('Enter');
  await expect(status(page)).toContainText('Message from the server menu');
  await page.keyboard.press('Escape');
  await deleteItem(page, 'whiteboard');
  await step(page, app, 'ArrowLeft');
  await step(page, app, 'ArrowLeft');
  expect(app.errors).toEqual([]);
});
