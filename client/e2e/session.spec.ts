import { expect, test, type Page } from '@playwright/test';
import { login, status, chatLine, watch } from './grid';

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
  await page.goto('/');
  await page.getByRole('button', { name: 'Settings' }).click();
  await expect(page.getByLabel('Microphone (Input)')).toBeFocused();
  await page.keyboard.press('Escape');
  await expect(page.getByRole('button', { name: 'Settings' })).toBeFocused();

  await login(page);
  await page.keyboard.press('/');
  await expect(status(page)).toContainText('Chat');
  await page.keyboard.type('hi');
  await page.keyboard.down('Enter');
  await page.keyboard.down('Enter'); // auto-repeat while held
  await page.keyboard.up('Enter');
  await expect(chatLine(page)).toContainText('hi');
  expect(app.sent('chat_submit')).toHaveLength(1);
  // A repeat arriving right after is its own log entry; neither replaces the other.
  await page.keyboard.press('/');
  await expect(status(page)).toContainText('Chat');
  await page.keyboard.type('hi');
  await page.keyboard.press('Enter');
  await expect(page.locator('#chatLog > p', { hasText: 'hi' })).toHaveCount(2);
  await expect(page.locator('#chatLog')).toHaveAttribute('role', 'log');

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
