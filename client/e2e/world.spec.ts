import { expect, type Page } from '@playwright/test';
import { deleteItem, login, pressUntil, status, chatLine, step, trackAudio, watch, type Watched, test, position, walkTo } from './grid';

/** Reads the player's square with C, as a player would, waiting for a fresh readout. */
async function square(page: Page, app: Watched) {
  const heard = (await app.spoken()).length;
  await page.keyboard.press('c');
  let text = '';
  // Speech groups lines that arrive together, such as reconnect messages, so find the readout within one.
  const readout = /-?\d+, -?\d+, -?\d+, .*Ground floor[.]$/;
  await expect.poll(async () => (text = (await app.spoken()).slice(heard).map(entry => readout.exec(entry)?.[0]).find(Boolean) ?? ''))
    .toMatch(readout);
  return text;
}

async function addItem(page: Page, letter: string, type: string) {
  await page.keyboard.press('Shift+A');
  await expect(status(page)).toContainText('Add item.');
  await pressUntil(page, letter, `${type}.`);
  await page.keyboard.press('Enter');
  await expect(chatLine(page)).toHaveText(new RegExp(`^You placed .+ [(]${type}[)]`));
}

async function reconnect(page: Page) {
  await page.getByRole('button', { name: 'Disconnect' }).click();
  await expect(page.locator('#gameCanvas')).toBeHidden();
  await page.getByRole('button', { name: 'Connect' }).click();
  await expect(page.locator('#gameCanvas')).toBeFocused({ timeout: 15_000 });
}

test('movement, discovery, item sound through layer toggles and deletion, restored position', async ({ browser }) => {
  const mover = await browser.newPage();
  const listener = await browser.newPage();
  const moverApp = await watch(mover);
  const listenerApp = await watch(listener);
  const playing = await trackAudio(listener);
  await login(mover);
  await login(listener, 'helper');

  const moverStart = position(moverApp);
  const listenerStart = position(listenerApp);
  await Promise.all([walkTo(mover, moverApp, { x: 8, y: 8 }), walkTo(listener, listenerApp, { x: 8, y: 8 })]);

  const [x, y, z] = (await square(mover, moverApp)).split(', ').map(Number);
  await step(mover, moverApp, 'ArrowRight');
  const moved = await square(mover, moverApp);
  expect(moved).toBe(`${x + 1}, ${y}, ${z}, Ground floor.`);
  await addItem(mover, 'c', 'clock');
  const placed = await chatLine(mover).innerText();
  const speechCount = (await moverApp.spoken()).length;
  await step(mover, moverApp, 'ArrowLeft');
  await step(mover, moverApp, 'ArrowRight');
  await expect.poll(async () => (await moverApp.spoken()).slice(speechCount).some(text => /\bclock\b/.test(text))).toBe(true);
  await expect(chatLine(mover)).toHaveText(placed);
  await mover.keyboard.press('i');
  await expect(status(mover)).toContainText('clock, here');

  // The listener hears the clock, and the item layer silences and restores it.
  await expect.poll(playing).toBe(1);
  await listener.keyboard.press('2');
  await expect(status(listener)).toHaveText('item layer off.');
  await expect.poll(playing).toBe(0);
  await listener.keyboard.press('2');
  await expect(status(listener)).toHaveText('item layer on.');
  await expect.poll(playing).toBe(1);

  // Deleting the item while it plays stops it for the listener.
  await deleteItem(mover, 'clock');
  await expect(chatLine(listener)).toHaveText('tester deleted clock (clock).');
  await expect.poll(playing).toBe(0);

  await reconnect(mover);
  expect(await square(mover, moverApp)).toBe(moved);
  await Promise.all([walkTo(mover, moverApp, moverStart), walkTo(listener, listenerApp, listenerStart)]);
  expect(moverApp.errors).toEqual([]);
  expect(listenerApp.errors).toEqual([]);
});

test('repeated movement, overlapping item sounds and reconnects leave no audio playing', async ({ browser }) => {
  const player = await browser.newPage();
  const listener = await browser.newPage();
  const playerApp = await watch(player);
  const listenerApp = await watch(listener);
  const playing = await trackAudio(listener);
  await login(player);
  await login(listener, 'helper');
  const playerStart = position(playerApp);
  const listenerStart = position(listenerApp);
  await Promise.all([walkTo(player, playerApp, { x: 9, y: 8 }), walkTo(listener, listenerApp, { x: 9, y: 8 })]);
  // The Switch preset announces each use, which the listener counts below.
  await player.keyboard.press('Shift+A');
  await expect(status(player)).toContainText('Add item.');
  await pressUntil(player, 's', 'Switch, preset.');
  await player.keyboard.press('Enter');
  await expect(chatLine(player)).toHaveText(/^You placed Switch/);
  const widgetSquare = position(playerApp);
  await step(player, playerApp, 'ArrowRight');
  await addItem(player, 'c', 'clock');
  await step(player, playerApp, 'ArrowLeft');
  await expect.poll(playing).toBeGreaterThan(0);

  for (let cycle = 0; cycle < 3; cycle++) {
    await step(player, playerApp, 'ArrowRight');
    await step(player, playerApp, 'ArrowLeft');
    expect(position(playerApp)).toEqual(widgetSquare);
    // The widget has a short use cooldown, so a use right after the last may be refused.
    await expect(async () => {
      await player.keyboard.press('Enter');
      await expect.poll(async () => (await listenerApp.spoken()).filter(text => text.startsWith('tester turns')).length,
        { timeout: 1000 }).toBe(cycle + 1);
    }).toPass({ timeout: 10_000 });
    await reconnect(player);
    await reconnect(listener);
  }
  await deleteItem(player, 'widget');
  await step(player, playerApp, 'ArrowRight');
  await deleteItem(player, 'clock');
  await expect.poll(playing, { timeout: 10_000 }).toBe(0);
  await Promise.all([walkTo(player, playerApp, playerStart), walkTo(listener, listenerApp, listenerStart)]);
  expect(playerApp.errors).toEqual([]);
  expect(listenerApp.errors).toEqual([]);
});
