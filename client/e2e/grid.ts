import { expect, test as base, type Page } from '@playwright/test';

/**
 * Playwright's test, closing every page a test opened when it ends. A page left open from an
 * earlier test could reconnect as the same account and sign the current test's page out.
 */
export const test = base.extend<{ closePages: void }>({
  closePages: [
    async ({ browser }, use) => {
      await use();
      await Promise.all(browser.contexts().map(context => context.close()));
    },
    { auto: true },
  ],
});

export const adminPassword = process.env.CHGRID_E2E_PASSWORD!;

type Packet = { type: string } & Record<string, unknown>;

/**
 * Records speech live-region deliveries and what the page
 * sends to the grid. Both are read from the outside; the app is not modified.
 */
export async function watch(page: Page) {
  const errors: string[] = [];
  const sent: Packet[] = [];
  const received: Packet[] = [];
  page.on('pageerror', error => errors.push(error.message));
  page.on('websocket', socket => {
    socket.on('framesent', ({ payload }) => { if (typeof payload === 'string') sent.push(JSON.parse(payload)); });
    socket.on('framereceived', ({ payload }) => { if (typeof payload === 'string') received.push(JSON.parse(payload)); });
  });
  await page.addInitScript(() => {
    const spoken: string[] = [];
    (window as unknown as { spoken: string[] }).spoken = spoken;
    new MutationObserver(records => {
      for (const record of records) {
        if (!['chgrid-speech-polite', 'chgrid-speech-assertive'].includes((record.target as Element).id)) continue;
        for (const node of record.addedNodes) if (node.textContent) spoken.push(node.textContent);
      }
    }).observe(document, { subtree: true, childList: true, characterData: true });
  });
  return {
    errors,
    sent: (type: string) => sent.filter(packet => packet.type === type),
    received: (type: string) => received.filter(packet => packet.type === type),
    spoken: () => page.evaluate(() => (window as unknown as { spoken: string[] }).spoken),
  };
}

export const status = (page: Page) => page.locator('#status');
/** The text of the newest visible buffered message, excluding its timestamp. */
export const chatLine = (page: Page) => page.locator('#chatLog li > span').last();

/** Logs in through the real form and waits for the grid to take keyboard focus. */
export async function login(page: Page, username = 'tester', password = adminPassword) {
  await page.goto('/');
  await expect(page.locator('#gridTitle')).toHaveText('Browser test grid');
  await page.getByLabel('Username').first().fill(username);
  await page.getByLabel('Password').first().fill(password);
  await page.getByRole('button', { name: 'Connect' }).click();
  await expect(page.locator('#gameCanvas')).toBeFocused({ timeout: 15_000 });
}

/** Registers a new account through the form; the grid admits it directly. */
export async function register(page: Page, username: string, password = 'player-password') {
  await page.goto('/');
  await page.getByRole('button', { name: 'Register' }).click();
  await page.locator('#registerUsername').fill(username);
  await page.locator('#registerPassword').fill(password);
  await page.locator('#registerPasswordConfirm').fill(password);
  await page.locator('#connectButton').click();
  await expect(page.locator('#gameCanvas')).toBeFocused({ timeout: 15_000 });
}

/**
 * Counts audio the page is actually playing: buffer sources that have not ended
 * and file-backed media elements that are not paused. Wraps the browser APIs from outside.
 */
export async function trackAudio(page: Page) {
  await page.addInitScript(() => {
    const sources = new Set<AudioBufferSourceNode>();
    const media = new Set<HTMLMediaElement>();
    const createBufferSource = BaseAudioContext.prototype.createBufferSource;
    BaseAudioContext.prototype.createBufferSource = function () {
      const node = createBufferSource.call(this);
      sources.add(node);
      node.addEventListener('ended', () => sources.delete(node));
      return node;
    };
    const play = HTMLMediaElement.prototype.play;
    HTMLMediaElement.prototype.play = function () { media.add(this); return play.call(this); };
    // Voice plays from a MediaStream; only file-backed media counts as world audio here.
    (window as unknown as { playing(): number }).playing = () => sources.size + [...media].filter(element => !element.paused && !element.srcObject).length;
  });
  return () => page.evaluate(() => (window as unknown as { playing(): number }).playing());
}

/** Press a first letter until the list reaches `text`; other rows may share the letter. */
export async function pressUntil(page: Page, letter: string, text: string | RegExp) {
  for (let tries = 0; ; tries += 1) {
    await page.keyboard.press(letter);
    try {
      await expect(status(page)).toHaveText(text, { timeout: 1000 });
      return;
    } catch (error) {
      if (tries >= 4) throw error;
    }
  }
}

export type Watched = Awaited<ReturnType<typeof watch>>;

/** The latest square confirmed by the grid for this page's current session. */
export function position(app: Watched): { x: number; y: number; z: number } {
  const welcome = app.received('welcome').at(-1)!;
  const current = app.received('update_position').filter(packet => packet.id === welcome.id).at(-1);
  const { x, y, z } = (current ?? welcome.player) as ReturnType<typeof position>;
  return { x, y, z };
}

/** Meet on an explicit square when the test accounts have saved positions. */
export async function walkTo(page: Page, app: Watched, target: { x: number; y: number }) {
  for (const [axis, forward, backward] of [['x', 'ArrowRight', 'ArrowLeft'], ['y', 'ArrowUp', 'ArrowDown']] as const) {
    let remaining = target[axis] - position(app)[axis];
    while (remaining !== 0) {
      await step(page, app, remaining > 0 ? forward : backward);
      const next = target[axis] - position(app)[axis];
      expect(Math.abs(next)).toBeLessThan(Math.abs(remaining));
      remaining = next;
    }
  }
}

/**
 * Walking follows held keys: hold the arrow until one move is sent, then wait for the grid to place us.
 * The grid may refuse a move that arrives early after the last one and resend our old square, so retry until we land.
 */
export async function step(page: Page, app: Watched, key: string) {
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

/** Delete the one item on the player's square through its item menu. */
export async function deleteItem(page: Page, type: string) {
  await page.keyboard.press('z');
  await expect(status(page)).toContainText('Items.');
  await pressUntil(page, 'd', 'Delete item');
  await page.keyboard.press('Enter');
  await expect(status(page)).toHaveText(/^Delete .+[?]/);
  await page.keyboard.press('ArrowDown');
  await expect(status(page)).toHaveText('Yes');
  await page.keyboard.press('Enter');
  await expect(chatLine(page)).toHaveText(new RegExp(`^You deleted .+ [(]${type}[)][.]$`));
}

export async function makePlaylist(page: Page, name: string) {
  const press = (key: string) => page.keyboard.press(key);
  const hear = (text: string) => expect(status(page)).toContainText(text);
  await press('Shift+W');
  await pressUntil(page, 's', 'Sounds');
  await press('Enter');
  await hear('Sound library. Sound');
  await pressUntil(page, 'p', 'Playlists');
  await press('Enter');
  await hear('Playlists. New playlist');
  await press('Enter');
  await hear('Playlist name');
  await page.keyboard.type(name);
  await press('Enter');
  await hear(`${name}. Add sound`);
  for (const [index, title] of ['Clock tick', 'Dice roll'].entries()) {
    if (index) await pressUntil(page, 'a', 'Add sound');
    await press('Enter');
    await hear('Add sound.');
    await pressUntil(page, title[0].toLowerCase(), title);
    await press('Enter');
    await hear(`${name}. ${index + 1}. ${title}`);
  }
  await press('Enter');
  await hear('Dice roll. Move up');
  await press('Enter');
  await hear(`${name}. 1. Dice roll`);
  await pressUntil(page, 's', 'Save playlist');
  await press('Enter');
  await hear('Playlist saved');
}
