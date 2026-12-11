import { expect } from '@playwright/test';
import { tmpdir } from 'node:os';
import { join } from 'node:path';
import { login, pressUntil, status, test, watch } from './grid';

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
