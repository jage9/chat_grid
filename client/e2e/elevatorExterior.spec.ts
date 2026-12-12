import { expect } from '@playwright/test';
import { login, pressUntil, status, step, test, watch } from './grid';

test('the elevator sound picker sets and clears an outside emitted sound', async ({ page, browser }) => {
  const app = await watch(page);
  await login(page, 'helper');
  const press = (key: string) => page.keyboard.press(key);
  await press('Shift+W');
  await pressUntil(page, 's', 'Sounds');
  await press('Enter');
  await expect(status(page)).toContainText('Sound library. Sound');
  await pressUntil(page, 'p', 'Playlists');
  await press('Enter');
  await expect(status(page)).toContainText('New playlist');
  await press('Enter');
  await expect(status(page)).toContainText('Playlist name');
  await page.keyboard.type('Motor mix');
  await press('Enter');
  await expect(status(page)).toContainText('Motor mix. Add sound');
  await press('Enter');
  await expect(status(page)).toContainText('Add sound.');
  await pressUntil(page, 'c', 'Clock tick');
  await press('Enter');
  await expect(status(page)).toContainText('1. Clock tick');
  await pressUntil(page, 's', 'Save playlist');
  await press('Enter');
  await expect(status(page)).toContainText('Playlist saved');
  await press('Escape');
  await press('Escape');
  await press('Escape');
  await step(page, app, 'ArrowRight');
  await page.keyboard.press('Shift+W');
  await pressUntil(page, 'e', /^Elevators/);
  await page.keyboard.press('Enter');
  await expect(status(page)).toContainText('Add elevator');
  await page.keyboard.press('Enter');
  await pressUntil(page, 'c', 'Create elevator');
  await page.keyboard.press('Enter');
  await expect.poll(() => app.received('elevator_upsert').length).toBeGreaterThan(0);
  type Car = { id: string; emitSound: string; emitVolume: number; outsideEmitSound?: string; outsideEmitVolume?: number; outsideSoundPlayback?: { entryName: string; sequence: number; elapsedMs: number } };
  const id = (app.received('elevator_upsert').at(-1)!.elevator as Car).id;
  const saved = () => app.received('elevator_upsert').map(packet => packet.elevator as Car)
    .filter(car => car.id === id).at(-1)!;

  // The grid broadcasts the elevator before the creation reply opens its editor.
  await expect(status(page)).toHaveText('Elevator. Name: Elevator.');
  await pressUntil(page, 'o', /^Outside emitted sound/);
  await page.keyboard.press('Enter');
  await expect(status(page)).toHaveText(/^Outside emitted sound.*\bSound[.]?$/);
  await pressUntil(page, 'p', 'Playlists');
  await press('Enter');
  await expect(status(page)).toContainText('Playlists');
  await pressUntil(page, 'm', 'Motor mix');
  await press('Enter');
  await expect.poll(() => saved().outsideSoundPlayback?.entryName).toBe('Clock tick');
  await expect(status(page)).toHaveText('Motor mix');
  const late = await browser.newPage();
  const peer = await watch(late);
  await login(late, 'tester');
  const projected = (peer.received('welcome').at(-1)?.elevators as Car[]).find(car => car.id === id)!;
  expect(projected.outsideSoundPlayback?.entryName).toBe('Clock tick');
  const joined = projected.outsideSoundPlayback!;
  expect(joined.elapsedMs).toBeGreaterThanOrEqual(0);
  const sequences = (listener: typeof app) => listener.received('elevator_upsert')
    .map(p => p.elevator as Car).filter(car => car.id === id)
    .map(car => car.outsideSoundPlayback?.sequence ?? 0);
  await expect.poll(() => sequences(peer).some(seq => seq > joined.sequence && sequences(app).includes(seq))).toBe(true);
  await press('Enter');
  await expect(status(page)).toContainText('Playlists. Motor mix');
  await press('Escape');
  await pressUntil(page, 's', 'Sound');
  await page.keyboard.press('Enter');
  await expect(status(page)).toContainText('Sounds');
  await pressUntil(page, 'c', 'Clock tick, Built-in');
  await page.keyboard.press('Enter');
  await expect.poll(() => saved().outsideEmitSound).toBe('sound:builtin-clock');
  expect(saved().emitSound ?? '').toBe('');

  await page.keyboard.press('ArrowDown');
  await expect(status(page)).toHaveText(/^Outside emit volume/);
  const cabinVolume = saved().emitVolume;
  await page.keyboard.press('ArrowLeft');
  await expect.poll(() => saved().outsideEmitVolume).toBe(99);
  await expect(status(page)).toContainText('99');
  expect(saved().emitVolume).toBe(cabinVolume);

  await page.keyboard.press('ArrowUp');
  await expect(status(page)).toHaveText(/^Outside emitted sound/);
  await page.keyboard.press('Enter');
  await expect(status(page)).toContainText('Clock tick');
  await pressUntil(page, 'n', 'None');
  const updates = app.received('elevator_upsert').length;
  await page.keyboard.press('Enter');
  await expect.poll(() => app.received('elevator_upsert').length).toBeGreaterThan(updates);
  expect(saved().outsideEmitSound ?? '').toBe('');

  await pressUntil(page, 'd', 'Delete elevator');
  await page.keyboard.press('Enter');
  await expect(status(page)).toContainText('Delete');
  await page.keyboard.press('ArrowDown');
  await page.keyboard.press('Enter');
  await expect.poll(() => app.received('elevator_remove').at(-1)?.elevatorId).toBe(id);
  await page.keyboard.press('Escape');
  await page.keyboard.press('Escape');
  await expect(page.locator('#gameCanvas')).toBeFocused();
  await step(page, app, 'ArrowLeft');
  // Leave the editor and remove the elevator before the logout announcement.
  expect(peer.errors).toEqual([]);
  await late.close();
  expect(app.errors).toEqual([]);
});
