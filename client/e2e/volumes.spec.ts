import { expect } from '@playwright/test';
import { login, pressUntil, status, test, watch } from './grid';

test('World Builder extends and slides a named region through elevation', async ({ page }) => {
  const app = await watch(page);
  await login(page, 'helper');
  await page.keyboard.press('Shift+W');
  await pressUntil(page, 'r', 'Regions');
  await page.keyboard.press('Enter');
  await expect(status(page)).toContainText('Add region');
  await page.keyboard.press('Enter');
  await expect(status(page)).toHaveText('Region. Name: Region.');
  type Region = { id: string; startZ: number; endZ: number };
  const saved = () => app.received('region_upsert').at(-1)?.region as Region | undefined;
  const initial = saved()!;
  expect(initial.endZ).toBe(initial.startZ);

  await pressUntil(page, 'e', `End Z: ${initial.startZ}`);
  await page.keyboard.press('ArrowRight');
  await expect.poll(saved).toMatchObject({ id: initial.id, startZ: initial.startZ, endZ: initial.startZ + 1 });
  await pressUntil(page, 's', /^Slide Z:/);
  await page.keyboard.press('ArrowRight');
  await expect.poll(saved).toMatchObject({ id: initial.id, startZ: initial.startZ + 1, endZ: initial.startZ + 2 });

  await pressUntil(page, 'd', 'Delete region');
  await page.keyboard.press('Enter');
  await expect(status(page)).toHaveText('Delete Region? No.');
  await page.keyboard.press('ArrowDown');
  await page.keyboard.press('Enter');
  await expect.poll(() => app.received('region_remove').at(-1)?.regionId).toBe(initial.id);
  expect(app.errors).toEqual([]);
});
