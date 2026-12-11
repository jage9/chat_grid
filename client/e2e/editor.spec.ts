import { expect, type Page } from '@playwright/test';
import { login, pressUntil, status, watch, test } from './grid';
import { adminRolesListSchema } from '../src/network/protocol';

async function openGridSettings(page: Page) {
  await page.keyboard.press('Shift+Z');
  await expect(status(page)).toContainText('Administration');
  await page.keyboard.press('g');
  await expect(status(page)).toContainText('Grid settings');
  await page.keyboard.press('Enter');
  await expect(status(page)).toContainText('Grid title');
}

test('role creation and deletion submit the grid’s offered actions', async ({ page }) => {
  const app = await watch(page);
  await login(page, 'helper');
  await page.keyboard.press('Shift+Z');
  await pressUntil(page, 'r', 'Role management');
  await page.keyboard.press('Enter');
  await expect(status(page)).toContainText('Roles.');
  const creation = adminRolesListSchema.parse(app.received('admin_roles_list').at(-1)).roleActions.add;
  if (creation?.executor.kind !== 'interaction') throw new Error('The grid did not offer role creation.');
  const roleName = 'contextreviewer';
  await pressUntil(page, 'a', 'Add role');
  await page.keyboard.press('Enter');
  await expect(status(page)).toContainText('Role name');
  await page.keyboard.type(roleName);
  await page.keyboard.press('Enter');
  const created = app.sent('admin_interaction').at(-1);
  expect(created).toMatchObject({ action: creation.executor.action, value: roleName });
  await expect.poll(() => app.received('admin_action_result').find(row => row.requestId === created?.requestId))
    .toMatchObject({ action: 'role_create', ok: true });
  await expect(status(page)).toContainText('Roles.');
  const catalog = adminRolesListSchema.parse(app.received('admin_roles_list').at(-1));
  const replacement = catalog.roles.find(role => role.name === roleName)?.replacementActions[0];
  if (replacement?.executor.kind !== 'interaction') throw new Error('The grid did not offer the replacement role.');

  await pressUntil(page, 'c', new RegExp(`^${roleName},`));
  await page.keyboard.press('Enter');
  await expect(status(page)).toContainText(`${roleName} permissions`);
  await pressUntil(page, 'd', /^Delete role/);
  await page.keyboard.press('Enter');
  await expect(status(page)).toContainText('Replacement role');
  await page.keyboard.press('Enter');
  const deleted = app.sent('admin_interaction').at(-1);
  expect(deleted).toMatchObject({ action: replacement.executor.action });
  await expect.poll(() => app.received('admin_action_result').find(row => row.requestId === deleted?.requestId))
    .toMatchObject({ action: 'role_delete', ok: true });
  await expect.poll(() => app.received('admin_roles_list').at(-1)?.roles).not.toEqual(expect.arrayContaining([expect.objectContaining({ name: roleName })]));
  expect(app.errors).toEqual([]);
});

test('stale coordinate edit is refused, the retry is accepted once, and demotion closes settings', async ({ browser }) => {
  const editor = await browser.newPage();
  const other = await browser.newPage();
  const app = await watch(editor);
  const otherApp = await watch(other);
  await login(editor);
  await login(other, 'helper');

  await openGridSettings(editor);
  await editor.keyboard.press('s');
  await expect(status(editor)).toContainText('Start square');
  await editor.keyboard.press('Enter');
  await expect(status(editor)).toContainText('Complete coordinates');
  const original = (await status(editor).textContent())!.match(/(-?\d+, -?\d+, -?\d+)/)![1];

  // Another admin changes the settings after the editor opened.
  await openGridSettings(other);
  await other.keyboard.press('m');
  await expect(status(other)).toContainText('Message of the day');
  await other.keyboard.press('Enter');
  await other.keyboard.type('Changed elsewhere');
  await other.keyboard.press('Enter');
  await expect.poll(() => otherApp.received('grid_settings_result').some(result => result.action === 'set' && result.ok)).toBe(true);

  await editor.keyboard.press('s');
  await editor.keyboard.press('Enter');
  await expect(status(editor)).toContainText('Grid settings changed. Review and retry.');
  await editor.keyboard.press('s');
  await editor.keyboard.press('Enter');
  await expect.poll(() => app.received('grid_settings_result').filter(result => result.action === 'set' && result.ok)).toHaveLength(1);
  await expect(editor.locator('#gameCanvas')).toBeFocused();
  expect(app.sent('grid_settings').filter(packet => packet.action === 'set')).toHaveLength(2);
  await editor.waitForTimeout(500); // leave room for a duplicate announcement
  const spoken = await app.spoken();
  // The accepted value is the whole announcement, said once after the refusal.
  expect(spoken.slice(spoken.indexOf('Grid settings changed. Review and retry.')).filter(text => text === original)).toHaveLength(1);

  // Losing the permission closes the open settings menu without a stale write.
  await other.keyboard.press('Escape');
  await other.keyboard.press('Shift+Z');
  await other.keyboard.press('c');
  await other.keyboard.press('Enter');
  await expect(status(other)).toContainText('Users.');
  const usersRequest = otherApp.sent('admin_interaction').at(-1)!;
  const targets = otherApp.received('admin_users_list').at(-1)!;
  expect(targets).toMatchObject({ requestId: usersRequest.requestId, operation: 'set_role' });
  await other.keyboard.press('t');
  await expect(status(other)).toHaveText(/^tester, admin/);
  await other.keyboard.press('Enter');
  await expect(status(other)).toContainText('Roles.');
  await other.keyboard.press('u');
  await expect(status(other)).toHaveText('user');
  await other.keyboard.press('Enter');
  await expect(status(editor)).toHaveText('Grid settings are no longer available.');
  const roleAction = otherApp.sent('admin_interaction').at(-1)!;
  await expect.poll(() => otherApp.received('admin_action_result').find(result => result.requestId === roleAction.requestId))
    .toMatchObject({ action: 'user_set_role', ok: true });
  await expect(editor.locator('#gameCanvas')).toBeFocused();
  await editor.keyboard.press('Enter');
  await editor.waitForTimeout(300);
  expect(app.sent('grid_settings').filter(packet => packet.action === 'set')).toHaveLength(2);
  expect(app.errors).toEqual([]);
});
