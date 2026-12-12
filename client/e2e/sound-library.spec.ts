import { expect } from '@playwright/test';
import { tmpdir } from 'node:os';
import { join } from 'node:path';
import { chatLine, deleteItem, login, makePlaylist, pressUntil, status, test, watch } from './grid';
import { soundLibraryResultSchema } from '../src/network/soundLibraryProtocol';

test('uploads, renames and confirms removal through the grid-authored Sound Library menu', async ({ page }) => {
  const app = await watch(page);
  await login(page, 'helper');
  await page.keyboard.press('Shift+W');
  await pressUntil(page, 's', 'Sounds');
  await page.keyboard.press('Enter');
  await expect(status(page)).toContainText('Sound library. Sound');
  await page.keyboard.press('Enter');
  await expect(status(page)).toContainText('Sounds. Upload file');

  const [chooser] = await Promise.all([page.waitForEvent('filechooser'), page.keyboard.press('Enter')]);
  await chooser.setFiles(join(tmpdir(), 'chgrid-e2e-tone.wav'));
  await expect(status(page)).toContainText('Name');
  await page.keyboard.press('Enter');
  const resource = (name: string) => {
    const current = app.received('sound_library_update').at(-1)?.sounds as { id: string; name: string }[] | undefined;
    return current?.find(sound => sound.name === name);
  };
  await expect.poll(() => resource('chgrid-e2e-tone')).toBeDefined();
  const id = resource('chgrid-e2e-tone')!.id;
  await expect(status(page)).toContainText('Sound uploaded');
  await pressUntil(page, 'c', 'chgrid-e2e-tone');
  await page.keyboard.press('Enter');
  await pressUntil(page, 'r', 'Rename');
  await page.keyboard.press('Enter');
  await expect(status(page)).toContainText('Name');
  await page.keyboard.press('Control+a');
  await page.keyboard.type('Context recording');
  await page.keyboard.press('Enter');
  await expect.poll(() => resource('Context recording')?.id).toBe(id);
  await expect(status(page)).toContainText('Sound renamed');

  await pressUntil(page, 'c', 'Context recording');
  await page.keyboard.press('Enter');
  await pressUntil(page, 'd', 'Delete sound');
  await page.keyboard.press('Enter');
  await expect(status(page)).toContainText('Delete Context recording?');
  const before = app.sent('sound_library').filter(packet => packet.action === 'context').length;
  await page.keyboard.press('ArrowDown');
  await page.keyboard.press('Enter');
  await expect.poll(() => app.sent('sound_library').filter(packet => packet.action === 'context')).toHaveLength(before + 1);
  const deletion = app.sent('sound_library').at(-1)!;
  await expect.poll(() => app.received('sound_library_result').find(packet => packet.requestId === deletion.requestId))
    .toMatchObject({ ok: true, message: 'Sound removed.' });
  expect(resource('Context recording')).toBeUndefined();
  expect(app.errors).toEqual([]);
});

test('submits a linked source type offered by the grid after the local name and URL drafts', async ({ page }) => {
  const app = await watch(page);
  await login(page, 'helper');
  await page.keyboard.press('Shift+W');
  await pressUntil(page, 's', 'Sounds');
  await page.keyboard.press('Enter');
  await page.keyboard.press('ArrowDown');
  await expect(status(page)).toContainText('Link');
  await page.keyboard.press('Enter');
  await expect(status(page)).toContainText('Links. Add link');
  await page.keyboard.press('Enter');
  await expect(status(page)).toContainText('Name');
  await page.keyboard.type('Browser station');
  await page.keyboard.press('Enter');
  await expect(status(page)).toContainText('Public audio URL');
  const url = 'http://127.0.0.1/live';
  await page.keyboard.type(url);
  await page.keyboard.press('Enter');
  await expect(status(page)).toContainText('Sound type. Recording');
  const response = soundLibraryResultSchema.parse(app.received('sound_library_result').at(-1));
  const stream = response.view?.rows.find(row => row.label === 'Live stream');
  expect(stream).toBeDefined();
  await page.keyboard.press('ArrowDown');
  await expect(status(page)).toContainText('Live stream');
  await page.keyboard.press('Enter');
  await expect.poll(() => app.sent('sound_library').filter(packet => packet.action === 'context').at(-1))
    .toMatchObject({ purpose: 'manage', name: 'Browser station', url, interaction: stream?.action });
  const submitted = app.sent('sound_library').filter(packet => packet.action === 'context').at(-1)!;
  expect(submitted).not.toHaveProperty('kind');
  await expect(status(page)).toContainText('Sound links must point to a public server.');
  expect(app.errors).toEqual([]);
});

test('builds a reusable playlist and reopens its saved order', async ({ page }) => {
  const app = await watch(page);
  await login(page, 'helper');
  const press = (key: string) => page.keyboard.press(key);
  const hear = (text: string) => expect(status(page)).toContainText(text);
  await makePlaylist(page, 'Chimes');
  await press('Enter');
  await hear('Chimes. Preview or stop');
  await pressUntil(page, 'e', 'Edit playlist');
  await press('Enter');
  await hear('Chimes. 1. Dice roll');
  await press('ArrowDown');
  await hear('2. Clock tick');
  expect(app.errors).toEqual([]);
});

test('the radio menu sets a shared random order for a playlist', async ({ page }) => {
  const app = await watch(page);
  await login(page, 'helper');
  const press = (key: string) => page.keyboard.press(key);
  await makePlaylist(page, 'Presets');
  for (let i = 0; i < 3; i++) await press('Escape');
  await press('Shift+A');
  await expect(status(page)).toContainText('Add item.');
  await pressUntil(page, 'r', 'radio.');
  await press('Enter');
  await expect(chatLine(page)).toHaveText(/^You placed radio/);
  await press('o');
  await expect(status(page)).toHaveText(/^title[: ,]+radio[.]?$/i);
  // Keep the selection revision stable while the menu is open.
  await pressUntil(page, 'e', /^enabled[,:]/i);
  await press('Enter');
  await expect(status(page)).toHaveText(/off/i);
  await pressUntil(page, 'e', /^emitted sound[,:]/i);
  await press('Enter');
  await expect(status(page)).toContainText('Sound');
  await pressUntil(page, 'p', 'Playlists');
  await press('Enter');
  await pressUntil(page, 'p', 'Presets');
  await press('Enter');
  await expect(status(page)).toHaveText('Presets');
  await press('Escape');
  await expect(page.locator('#gameCanvas')).toBeFocused();
  await press('Shift+I');
  await expect(status(page)).toHaveText(/^\d+ items?\./);
  await pressUntil(page, 'r', /^radio, here/);
  await press('Shift+F10');
  await expect(status(page)).toContainText('Item actions.');
  await pressUntil(page, 'r', 'Random, off');
  await press('Enter');
  await expect.poll(() => app.received('item_action_result').at(-1)).toMatchObject({
    ok: true, action: 'playback', message: 'Random on.',
  });
  expect(app.sent('item_playback_action').at(-1)?.action).toBe('random');
  await press('Escape');
  await deleteItem(page, 'radio');
  expect(app.errors).toEqual([]);
});
