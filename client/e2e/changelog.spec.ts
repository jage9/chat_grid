import { expect, test } from '@playwright/test';

test('the changelog links to audiogame-utils', async ({ page }) => {
  await page.goto('/');
  await page.getByRole('button', { name: 'Show updates' }).click();
  const updates = page.locator('#updatesPanel');
  await expect(updates.getByRole('link', { name: 'audiogame-utils', exact: true }))
    .toHaveAttribute('href', 'https://github.com/cartertemm/audiogame-utils');
});
