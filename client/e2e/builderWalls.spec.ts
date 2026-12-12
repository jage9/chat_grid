import { expect, type Page } from '@playwright/test';
import { login, pressUntil, status, test, watch } from './grid';

async function openWalls(page: Page) {
  await page.keyboard.press('Shift+W');
  await expect(status(page)).toHaveText('World Builder. Walls.');
  await page.keyboard.press('Enter');
  await expect(status(page)).toHaveText('Walls. Add wall.');
}

async function selectUpperDoor(page: Page) {
  await pressUntil(page, 'd', 'Doors');
  await page.keyboard.press('Enter');
  await expect(status(page)).toHaveText('Brick doors. Add door.');
  await page.keyboard.press('Enter');
  await expect(status(page)).toHaveText('Add door. Edge 1, 0, 1, elevation 0.');
  await page.keyboard.press('ArrowDown');
  await expect(status(page)).toHaveText('Edge 1, 0, 1, elevation 40');
}

test('sliding a two-floor wall invalidates stale door placement and deletion', async ({ page, browser }) => {
  const app = await watch(page);
  await login(page);
  await openWalls(page);
  await page.keyboard.press('Enter');
  await expect(status(page)).toHaveText('Wall presets. Brick.');
  await page.keyboard.press('Enter');
  await expect(status(page)).toHaveText('Wall side. North.');
  await page.keyboard.press('Enter');
  await expect(status(page)).toHaveText('Brick. Type: Brick.');
  const saved = () => app.received('structure_upsert').at(-1)?.structure;
  await pressUntil(page, 'e', 'End Z: 0');
  for (let i = 0; i < 4; i++) await page.keyboard.press('PageUp');
  await expect(status(page)).toHaveText('40');
  await expect.poll(saved).toMatchObject({ startZ: 0, endZ: 40, doors: [] });

  const other = await browser.newPage();
  const helper = await watch(other);
  await login(other, 'helper');
  await openWalls(other);
  await pressUntil(other, 'b', /^Brick, .*elevation 0 to 40/);
  await other.keyboard.press('Enter');
  await expect(status(other)).toHaveText('Brick. Type: Brick.');
  await pressUntil(other, 's', 'Slide Z: 0 to 40');

  await selectUpperDoor(page);
  await other.keyboard.press('ArrowLeft');
  await expect.poll(saved).toMatchObject({ startZ: -1, endZ: 39 });
  await page.keyboard.press('Enter');
  const creation = () => app.received('builder_authoring_result').filter(reply => reply.action === 'create').at(-1);
  await expect.poll(creation).toMatchObject({ ok: false, message: 'Wall changed. Review and retry.' });
  expect(saved()).toMatchObject({ doors: [] });

  await other.keyboard.press('ArrowRight');
  await expect.poll(saved).toMatchObject({ startZ: 0, endZ: 40 });
  await selectUpperDoor(page);
  await page.keyboard.press('Enter');
  await expect.poll(creation).toMatchObject({ ok: true });
  expect(saved()).toMatchObject({ doors: [{ offset: 0, z: 40 }] });
  // Leave the other builder's deletion confirmation open upstairs.
  await pressUntil(other, 'd', 'Doors');
  await other.keyboard.press('Enter');
  await expect(status(other)).toHaveText('Brick doors. Add door.');
  await other.keyboard.press('ArrowDown');
  await expect(status(other)).toHaveText(/Door.*elevation 40/);
  await other.keyboard.press('Enter');
  await expect(status(other)).toHaveText(/^Door settings[.] Name, Door/);
  await pressUntil(other, 'd', 'Delete door');
  await other.keyboard.press('Enter');
  await expect(status(other)).toHaveText('Delete Door? No.');

  // Move the door straight to the ground floor. There are no platforms between floors.
  await pressUntil(page, 's', 'Slide Z: 0 to 40');
  await page.keyboard.press('Enter');
  await expect(status(page)).toHaveText('Edit Slide Z: 0');
  await page.keyboard.type('-40');
  await page.keyboard.press('Enter');
  await expect(status(page)).toHaveText('-40 to 0');
  expect(saved()).toMatchObject({ startZ: -40, endZ: 0, doors: [{ offset: 0, z: 0 }] });
  await other.keyboard.press('ArrowDown');
  await other.keyboard.press('Enter');
  await expect.poll(() => helper.received('door_action_result').at(-1))
    .toMatchObject({ action: 'remove', ok: false, message: 'Door changed. Review and retry.' });
  expect(saved()).toMatchObject({ doors: [{ offset: 0, z: 0 }] });
  await pressUntil(page, 'd', 'Delete wall');
  await page.keyboard.press('Enter');
  await expect(status(page)).toHaveText(/^Delete Brick .* No[.]$/);
  await page.keyboard.press('ArrowDown');
  await page.keyboard.press('Enter');
  await expect.poll(() => app.received('structure_remove').at(-1)?.structureId)
    .toBe(app.received('structure_action_result')[0].structureId);
  expect(app.errors).toEqual([]);
});
