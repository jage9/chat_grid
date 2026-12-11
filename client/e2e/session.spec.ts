import { expect, type Page } from '@playwright/test';
import { deleteItem, login, pressUntil, register, status, chatLine, watch, test } from './grid';

/** Lists the sound files whose decoded audio has started playing, in order. */
async function trackStartedSamples(page: Page) {
  await page.addInitScript(() => {
    const urls = new WeakMap<object, string>();
    const started: string[] = [];
    const nativeFetch = window.fetch;
    window.fetch = async (...args) => {
      const response = await nativeFetch(...args);
      const read = response.arrayBuffer.bind(response);
      response.arrayBuffer = async () => {
        const data = await read();
        urls.set(data, response.url);
        return data;
      };
      return response;
    };
    const decode = BaseAudioContext.prototype.decodeAudioData;
    BaseAudioContext.prototype.decodeAudioData = function (this: BaseAudioContext, data: ArrayBuffer) {
      const url = urls.get(data);
      return decode.call(this, data).then(buffer => {
        if (url) urls.set(buffer, url);
        return buffer;
      });
    } as typeof decode;
    const start = AudioBufferSourceNode.prototype.start;
    AudioBufferSourceNode.prototype.start = function (...args: Parameters<typeof start>) {
      if (this.buffer) started.push(urls.get(this.buffer) ?? '');
      return start.apply(this, args);
    };
    (window as unknown as { startedSamples(): string[] }).startedSamples = () => [...started];
  });
  return () => page.evaluate(() => (window as unknown as { startedSamples(): string[] }).startedSamples());
}

test('settings focus, chat once on held Enter, reconnect', async ({ page }) => {
  const app = await watch(page);
  const startedSamples = await trackStartedSamples(page);
  // A player can issue commands as soon as the grid takes focus.
  await page.addInitScript(() => {
    document.addEventListener('focusin', event => {
      if ((event.target as Element).id === 'gameCanvas') {
        document.documentElement.dataset.connectionAtFocus = document.querySelector('#connectionStatus')?.textContent ?? '';
      }
    }, { capture: true });
  });
  await page.goto('/');
  await page.getByRole('button', { name: 'Settings' }).click();
  await expect(page.getByLabel('Microphone (Input)')).toBeFocused();
  await page.keyboard.press('Escape');
  await expect(page.getByRole('button', { name: 'Settings' })).toBeFocused();

  await login(page);
  await expect(page.locator('html')).toHaveAttribute('data-connection-at-focus', /Connected to server/);
  await page.keyboard.press('/');
  await expect(status(page)).toContainText('Chat');
  await page.keyboard.type('hi');
  await page.keyboard.down('Enter');
  await page.keyboard.down('Enter'); // auto-repeat while held
  await page.keyboard.up('Enter');
  await expect(chatLine(page)).toContainText('hi');
  expect(app.sent('chat_submit')).toHaveLength(1);
  await expect(page.locator('#chatLog')).toHaveAttribute('aria-live', 'off');
  await expect.poll(async () => (await app.spoken()).filter(text => text === 'tester: hi').length).toBe(1);

  const logouts = async () => (await startedSamples()).filter(url => url.endsWith('/sounds/logout.ogg')).length;
  expect(await logouts()).toBe(0);
  await page.getByRole('button', { name: 'Disconnect' }).click();
  await expect(page.locator('#gameCanvas')).toBeHidden();
  await expect.poll(logouts).toBe(1);
  await page.getByRole('button', { name: 'Connect' }).click();
  await expect(page.locator('#gameCanvas')).toBeFocused({ timeout: 15_000 });
  expect(await logouts()).toBe(1);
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

test('public, private, system and item messages share visible history and library review', async ({ browser }) => {
  const player = await browser.newPage();
  const sender = await browser.newPage();
  const app = await watch(player);
  const senderApp = await watch(sender);
  // Helper keeps builder permissions when earlier editor tests demote tester.
  await login(player, 'helper');
  const senderName = `buffer${Date.now() % 100000}`;
  await register(sender, senderName);

  async function chat(text: string) {
    const prompts = senderApp.received('command_text_result').length;
    await sender.keyboard.press('/');
    await expect.poll(() => senderApp.received('command_text_result').length).toBe(prompts + 1);
    await expect(status(sender)).toContainText('Chat');
    await sender.keyboard.type(text);
    const results = senderApp.received('chat_submit_result').length;
    await sender.keyboard.press('Enter');
    await expect.poll(() => senderApp.received('chat_submit_result').length).toBe(results + 1);
    expect(senderApp.received('chat_submit_result').at(-1)?.ok).toBe(true);
  }

  await chat('buffer public');
  await expect(chatLine(player)).toHaveText(`${senderName}: buffer public`);
  await expect(player.locator('#chatLog time')).toHaveCount(0);
  await expect(player.getByRole('button', { name: 'History', exact: true })).toBeVisible();
  await expect(player.getByLabel('Message buffer')).toBeHidden();
  await chat('/me waves for buffers');
  await expect(chatLine(player)).toHaveText(`${senderName} waves for buffers`);
  await chat('/msg helper buffer private');
  await expect(chatLine(player)).toHaveText(`Private from ${senderName}: buffer private`);
  for (const text of [`${senderName}: buffer public`, `${senderName} waves for buffers`, `Private from ${senderName}: buffer private`]) {
    await expect.poll(async () => (await app.spoken()).join(' ').split(text).length - 1).toBe(1);
  }

  await player.keyboard.press(']');
  await expect(player.locator('.message-history-category')).toHaveText('Public');
  const publicMessages = player.locator('#chatLog li > span');
  await expect(publicMessages).toHaveText([`${senderName}: buffer public`, `${senderName} waves for buffers`]);
  const publicCount = await publicMessages.count();
  await player.keyboard.press('Shift+,');
  await expect.poll(async () => (await app.spoken()).at(-1)).toBe(`${senderName}: buffer public`);
  await expect(publicMessages).toHaveCount(publicCount);
  await player.keyboard.press(']');
  await expect(player.locator('.message-history-category')).toHaveText('Private');
  await expect(player.locator('#chatLog li > span')).toHaveText([`Private from ${senderName}: buffer private`]);

  await player.keyboard.press('Shift+]');
  await expect(player.locator('.message-history-category')).toHaveText('System');
  await player.keyboard.press('Shift+Period');
  await player.keyboard.press('c');
  await expect(status(player)).toHaveText(/^-?\d+, -?\d+, -?\d+, .+[.]$/);
  const readout = await status(player).innerText();
  await expect(chatLine(player)).toHaveText(readout);
  await player.keyboard.press('Shift+A');
  await expect(status(player)).toContainText('Add item.');
  await pressUntil(player, 'c', 'clock.');
  await player.keyboard.press('Enter');
  await expect(chatLine(player)).toHaveText(/^You placed .+ [(]clock[)]/);
  const placed = await chatLine(player).innerText();
  await expect.poll(async () => (await app.spoken()).join(' ').split(placed).length - 1).toBe(1);
  await player.keyboard.press('Shift+[');
  await expect(player.locator('.message-history-category')).toHaveText('All');
  await player.keyboard.press('Shift+Period');
  await expect(player.locator('#chatLog li > span').filter({ hasText: placed })).toHaveCount(1);
  await deleteItem(player, 'clock');

  const history = player.locator('#chatLog ol');
  await expect.poll(() => history.evaluate(list => list.scrollHeight > list.clientHeight)).toBe(true);
  await history.hover();
  await player.mouse.wheel(0, -1000);
  await expect.poll(() => history.evaluate(list => list.scrollTop)).toBe(0);
  const historicalMessages = await player.locator('#chatLog li > span').allTextContents();
  await chat('arrived while reviewing history');
  await expect(status(player)).toHaveText(`${senderName}: arrived while reviewing history`);
  await expect.poll(() => history.evaluate(list => list.scrollTop)).toBe(0);
  await expect(player.locator('#chatLog li > span')).toHaveText(historicalMessages);

  await history.hover();
  await player.mouse.wheel(0, 10000);
  await expect(chatLine(player)).toHaveText(`${senderName}: arrived while reviewing history`);
  await chat('arrived after returning to latest');
  await expect(chatLine(player)).toHaveText(`${senderName}: arrived after returning to latest`);
  await expect.poll(() => history.evaluate(list => list.scrollHeight - list.clientHeight - list.scrollTop)).toBeLessThanOrEqual(1);

  await player.setViewportSize({ width: 390, height: 500 });
  await player.getByRole('button', { name: 'History', exact: true }).click();
  const dialog = player.getByRole('dialog', { name: 'Message history' });
  await expect(dialog).toBeVisible();
  await expect(dialog.getByLabel('Message buffer')).toHaveValue('All');
  await expect(dialog.locator('time').first()).toBeVisible();
  await expect.poll(() => history.evaluate(list => list.scrollHeight > list.clientHeight)).toBe(true);
  await history.hover();
  await player.mouse.wheel(0, -1000);
  await expect.poll(() => history.evaluate(list => list.scrollTop)).toBe(0);
  const expandedMessages = await player.locator('#chatLog li > span').allTextContents();
  await chat('arrived while expanded history is scrolled');
  await expect(status(player)).toHaveText(`${senderName}: arrived while expanded history is scrolled`);
  await expect.poll(() => history.evaluate(list => list.scrollTop)).toBe(0);
  await expect(player.locator('#chatLog li > span')).toHaveText(expandedMessages);
  await dialog.getByRole('button', { name: 'Close', exact: true }).click();
  await expect(dialog).toBeHidden();
  await expect(player.getByRole('button', { name: 'History', exact: true })).toBeFocused();
  expect(app.errors).toEqual([]);
});
