import { expect, test, type Page } from '@playwright/test';
import { login, pressUntil, status, trackAudio, watch } from './grid';

type Watched = Awaited<ReturnType<typeof watch>>;

/**
 * Walking follows held keys: hold the arrow until one move is sent, then wait for the grid to place us.
 * The grid may refuse a move that arrives early after the last one and resend our old square, so retry until we land.
 */
async function step(page: Page, app: Watched, key: string) {
  const placements = () => {
    const ids = new Set(app.received('welcome').map(packet => packet.id));
    return app.received('update_position').filter(packet => ids.has(packet.id));
  };
  const square = () => { const last = placements().at(-1); return last ? `${last.x},${last.y},${last.z}` : ''; };
  const start = square();
  await expect(async () => {
    const moves = app.sent('move').length;
    const before = placements().length;
    await page.keyboard.down(key);
    await expect.poll(() => app.sent('move').length, { intervals: [10] }).toBeGreaterThan(moves);
    await page.keyboard.up(key);
    await expect.poll(() => placements().length).toBeGreaterThan(before);
    expect(square()).not.toBe(start);
  }).toPass({ timeout: 10_000 });
}

/** Reads the player's square with C, as a player would, waiting for a fresh readout. */
async function square(page: Page, app: Watched) {
  const heard = (await app.spoken()).length;
  await page.keyboard.press('c');
  let text = '';
  await expect.poll(async () => (text = (await app.spoken()).slice(heard).find(entry => /^-?\d+, -?\d+, -?\d+, /.test(entry)) ?? ''))
    .toMatch(/Ground floor[.]$/);
  return text;
}

async function addItem(page: Page, letter: string, type: string) {
  await page.keyboard.press('Shift+A');
  await expect(status(page)).toContainText('Add item.');
  await pressUntil(page, letter, `${type}.`);
  await page.keyboard.press('Enter');
  await expect(status(page)).toHaveText(new RegExp(`^You placed .+ [(]${type}[)]`));
}

async function deleteItem(page: Page, type: string) {
  await page.keyboard.press('z');
  await expect(status(page)).toContainText('Items.');
  await pressUntil(page, 'd', 'Delete item');
  await page.keyboard.press('Enter');
  await expect(status(page)).toHaveText(/^Delete .+[?]/);
  await page.keyboard.press('ArrowDown');
  await expect(status(page)).toHaveText('Yes');
  await page.keyboard.press('Enter');
  await expect(status(page)).toHaveText(new RegExp(`^You deleted .+ [(]${type}[)][.]$`));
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

  const [x, y, z] = (await square(mover, moverApp)).split(', ').map(Number);
  await step(mover, moverApp, 'ArrowRight');
  const moved = await square(mover, moverApp);
  expect(moved).toBe(`${x + 1}, ${y}, ${z}, Ground floor.`);
  await addItem(mover, 'c', 'clock');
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
  await expect(status(listener)).toHaveText('tester deleted clock (clock).');
  await expect.poll(playing).toBe(0);

  await reconnect(mover);
  expect(await square(mover, moverApp)).toBe(moved);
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
  // The Switch preset announces each use, which the listener counts below.
  await player.keyboard.press('Shift+A');
  await expect(status(player)).toContainText('Add item.');
  await pressUntil(player, 's', 'Switch, preset.');
  await player.keyboard.press('Enter');
  await expect(status(player)).toHaveText(/^You placed Switch/);
  const widgetSquare = await square(player, playerApp);
  await step(player, playerApp, 'ArrowRight');
  await addItem(player, 'c', 'clock');
  await step(player, playerApp, 'ArrowLeft');
  await expect.poll(playing).toBeGreaterThan(0);

  for (let cycle = 0; cycle < 3; cycle++) {
    await step(player, playerApp, 'ArrowRight');
    await step(player, playerApp, 'ArrowLeft');
    expect(await square(player, playerApp)).toBe(widgetSquare);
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
  expect(playerApp.errors).toEqual([]);
  expect(listenerApp.errors).toEqual([]);
});
