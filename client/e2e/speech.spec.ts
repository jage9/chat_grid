import { expect } from '@playwright/test';
import { chatLine, login, register, status, test, watch } from './grid';

type Output = 'cancel' | { text: string; voice?: string; rate: number; pitch: number; volume: number };

test('device settings switch grid announcements between the screen reader and built-in speech', async ({ page, browser }) => {
  const app = await watch(page);
  await page.addInitScript(() => {
    const speech: Output[] = [];
    Object.defineProperty(window, 'speechSynthesis', { value: Object.assign(new EventTarget(), {
      speech,
      getVoices: () => [
        { voiceURI: 'test-voice', name: 'Avery', lang: 'en-US' },
        { voiceURI: 'long', name: 'A very long multilingual browser voice name that exceeds the mobile viewport', lang: 'en-US' },
      ],
      cancel: () => speech.push('cancel'),
      speak: ({ text, voice, rate, pitch, volume }: SpeechSynthesisUtterance) => {
        if (text.trim()) speech.push({ text, voice: voice?.name, rate, pitch, volume });
      },
    }) });
    window.SpeechSynthesisUtterance = class {
      constructor(public text: string) {}
    } as typeof SpeechSynthesisUtterance;
  });
  const speech = () => page.evaluate(() => (speechSynthesis as SpeechSynthesis & { speech: Output[] }).speech);
  const settings = page.getByRole('dialog', { name: 'Settings' });
  const mode = settings.getByRole('combobox', { name: 'Announcement output' });
  async function openSettings() {
    await page.keyboard.press('Alt+s');
    await page.keyboard.press('Enter');
    await expect(settings.getByLabel('Microphone (Input)')).toBeFocused();
    await expect(mode).toBeVisible();
  }

  await page.goto('/');
  await page.setViewportSize({ width: 320, height: 480 });
  await openSettings();
  expect(await settings.locator('.modal-content').evaluate(panel => panel.scrollWidth <= panel.clientWidth)).toBe(true);
  await expect(mode).toHaveValue('aria');
  expect(await speech()).toEqual([]);
  await mode.press('ArrowDown');
  await expect(mode).toHaveValue('tts');
  await settings.getByRole('combobox', { name: 'Speech voice' }).press('ArrowDown');
  await settings.getByRole('slider', { name: 'Speech rate' }).press('ArrowRight');
  await settings.getByRole('slider', { name: 'Speech pitch' }).press('ArrowLeft');
  await settings.getByRole('slider', { name: 'Speech volume' }).press('ArrowLeft');
  await page.keyboard.press('Escape');
  await expect(page.getByRole('button', { name: 'Settings' })).toBeFocused();

  // Login loads the page again. Check the saved preferences on a real incoming message.
  await login(page, 'helper');
  const sender = await browser.newPage();
  await register(sender, 'narrator');
  await sender.keyboard.press('/');
  await expect(status(sender)).toContainText('Chat');
  await sender.keyboard.type('Welcome aboard');
  await sender.keyboard.press('Enter');
  const message = 'narrator: Welcome aboard';
  await expect(chatLine(page)).toHaveText(message);
  const voice = { voice: 'Avery', rate: 1.1, pitch: 0.9, volume: 0.95 };
  await expect.poll(async () => (await speech()).at(-1)).toEqual({ ...voice, text: message });
  await page.keyboard.press(']');
  const events = await speech();
  expect(events.filter(event => event !== 'cancel' && event.text.includes(message))).toHaveLength(1);
  expect(events.slice(-2)).toEqual(['cancel', { ...voice, text: 'Public: 1 item' }]);
  expect(await app.spoken()).toEqual([]);

  // Disconnect stops queued speech, but the same account can still review its history.
  await page.getByRole('button', { name: 'Disconnect' }).click();
  await expect.poll(async () => (await speech()).slice(-2)).toEqual(['cancel', { ...voice, text: 'Disconnected.' }]);
  let dropSocket!: () => Promise<void>;
  await page.routeWebSocket(/\/ws(?:\?|$)/, socket => {
    socket.connectToServer();
    dropSocket = () => socket.close();
  });
  await page.getByRole('button', { name: 'Connect' }).click();
  await expect(page.locator('#gameCanvas')).toBeFocused();
  await expect(chatLine(page)).toHaveText(message);
  await openSettings();
  await mode.press('ArrowUp');
  await expect(mode).toHaveValue('aria');
  await page.keyboard.press('Escape');
  await page.keyboard.press('Alt+1');
  const beforeReview = await speech();
  await page.keyboard.press('Shift+Period');
  await expect.poll(app.spoken).toEqual([message]);
  expect(await speech()).toEqual(beforeReview);
  // Teardown must stop the old queue before announcing the automatic retry.
  await dropSocket();
  await expect.poll(app.spoken).toEqual([message, 'Disconnected from server. Reconnecting...']);
  expect(app.errors).toEqual([]);
});
