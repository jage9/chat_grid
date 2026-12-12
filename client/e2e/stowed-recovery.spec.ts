import { adminRolesListSchema } from '../src/network/protocol';
import { expect, type Page } from '@playwright/test';
import { addItem, chatLine, deleteItem, login, pickUp, position, pressUntil, register, status, step, trackEmitterMedia, walkTo, watch, type Watched, test } from './grid';

const keeperName = 'stowkeeper';
const keeperPassword = 'player-password';

/** Turn one permission of the user role on or off through Role management. */
async function setUserRolePermission(page: Page, app: Watched, permission: string, enabled: boolean) {
  await page.keyboard.press('Shift+Z');
  await expect(status(page)).toContainText('Administration');
  await pressUntil(page, 'r', 'Role management');
  await page.keyboard.press('Enter');
  await expect(status(page)).toContainText('Roles.');
  await pressUntil(page, 'u', /^user, /);
  await page.keyboard.press('Enter');
  await expect(status(page)).toHaveText('user permissions.');
  const catalog = adminRolesListSchema.parse(app.received('admin_roles_list').at(-1));
  const rows = catalog.roles.find(row => row.name === 'user')!.editorActions;
  const target = rows.findIndex(row => row.id === permission);
  expect(target).toBeGreaterThanOrEqual(0);
  for (let index = 0; index < target; ++index) await page.keyboard.press('ArrowDown');
  await expect(status(page)).toHaveText(`${permission}: ${enabled ? 'off' : 'on'}`);
  const results = app.received('admin_action_result').length;
  await page.keyboard.press('Enter');
  await expect.poll(() => app.received('admin_action_result').slice(results).find(row => row.action === 'role_update_permissions'))
    .toMatchObject({ ok: true, permissionValue: { role: 'user', permission, enabled } });
  await page.keyboard.press('Escape');
  await expect(status(page)).toHaveText('Roles.');
  await page.keyboard.press('Escape');
  await expect(status(page)).toHaveText('Cancelled.');
}

/** Open Administration > Recover stowed items and walk to the holder's item choices. */
async function openHeldItem(page: Page, holder = keeperName, owner = keeperName, type = 'widget') {
  await page.keyboard.press('Shift+Z');
  await expect(status(page)).toContainText('Administration');
  await pressUntil(page, 'r', 'Recover stowed items');
  await page.keyboard.press('Enter');
  await expect(status(page)).toContainText('Stowed items.');
  await pressUntil(page, holder[0], `${holder}, 1 item`);
  await page.keyboard.press('Enter');
  await expect(status(page)).toHaveText(`Items held by ${holder}. ${type} (${type}), owned by ${owner}.`);
  await page.keyboard.press('Enter');
  await expect(status(page)).toHaveText(`Recover ${type}. Place here.`);
}

test('Recover stowed items follows item.recover, refuses a stale choice and places the item where the admin stands', async ({ browser }) => {
  // A player leaves the grid holding a widget, so it is stowed with their account.
  const keeper = await browser.newPage();
  const keeperApp = await watch(keeper);
  await register(keeper, keeperName, keeperPassword);
  await addItem(keeper, 'w', 'widget');
  await pickUp(keeper, keeperApp, 'widget');
  const itemId = keeperApp.sent('item_pickup').at(-1)?.itemId;
  expect(itemId).toBeTruthy();
  await keeper.close();

  // A member's Administration menu has no recovery until their role is granted it.
  const member = await browser.newPage();
  const memberApp = await watch(member);
  await register(member, 'stowmember');
  expect(memberApp.received('auth_result').at(-1)?.adminMenuActions)
    .not.toEqual(expect.arrayContaining([expect.objectContaining({ id: 'recover_items' })]));
  await member.keyboard.press('Shift+Z');
  await expect(status(member)).toHaveText('Administration. List users.');
  await member.keyboard.press('r');
  await expect(status(member)).toHaveText('Administration. List users.');
  await member.keyboard.press('Escape');

  const admin = await browser.newPage();
  const adminApp = await watch(admin);
  await login(admin, 'helper');
  await setUserRolePermission(admin, adminApp, 'item.recover', true);
  await expect.poll(() => memberApp.received('auth_permissions').at(-1)?.adminMenuActions)
    .toEqual(expect.arrayContaining([expect.objectContaining({ id: 'recover_items' })]));
  await openHeldItem(member);
  const beforeDenial = memberApp.sent('admin_interaction').length;
  await member.keyboard.press('ArrowDown');
  await member.keyboard.press('Enter');
  await expect(status(member)).toHaveText(`${keeperName} already owns this item.`);
  expect(memberApp.sent('admin_interaction')).toHaveLength(beforeDenial);

  // Withdrawing the grant closes the open recovery levels and removes the entry.
  await setUserRolePermission(admin, adminApp, 'item.recover', false);
  await expect.poll(() => memberApp.received('auth_permissions').at(-1)?.adminMenuActions)
    .not.toEqual(expect.arrayContaining([expect.objectContaining({ id: 'recover_items' })]));
  await expect(status(member)).toHaveText('Administration. List users.');
  const sent = memberApp.sent('admin_interaction').length;
  await member.keyboard.press('Enter');
  await expect(status(member)).toContainText('Users.');
  expect(memberApp.sent('admin_interaction').slice(sent)).toEqual([
    expect.objectContaining({ action: { id: 'admin.open', data: { action: 'list_users' } } }),
  ]);
  await member.close();

  // The admin stands on a square of their own and opens the widget's choices.
  await step(admin, adminApp, 'ArrowRight');
  await step(admin, adminApp, 'ArrowRight');
  await openHeldItem(admin);

  // The keeper logs back in under that open screen; their widget returns to their hands.
  const returning = await browser.newPage();
  const returningApp = await watch(returning);
  await login(returning, keeperName, keeperPassword);
  await returning.keyboard.press('h');
  await expect.poll(async () => (await returningApp.spoken()).at(-1)).toBe('Holding 1 item. widget.');
  const results = adminApp.received('admin_action_result').length;
  await admin.keyboard.press('Enter');
  await expect(status(admin)).toHaveText('That item is no longer stowed.');
  expect(adminApp.received('admin_action_result').slice(results)).toEqual([
    expect.objectContaining({ action: 'item_recover', ok: false }),
  ]);
  await returning.keyboard.press('Escape');
  await returning.keyboard.press('h');
  await expect.poll(async () => (await returningApp.spoken()).at(-1)).toBe('Holding 1 item. widget.');
  const departures = adminApp.received('user_left').length;
  await returning.close();
  // The grid announces the departure once the widget is stowed again.
  await expect.poll(() => adminApp.received('user_left').length).toBeGreaterThan(departures);

  // Reopening the widget's choices offers it afresh.
  await admin.keyboard.press('Escape');
  await expect(status(admin)).toHaveText(`Items held by ${keeperName}. widget (widget), owned by ${keeperName}.`);
  await admin.keyboard.press('Enter');
  await expect(status(admin)).toHaveText('Recover widget. Place here.');
  await admin.keyboard.press('Enter');
  await expect(status(admin)).toHaveText(/^Placed widget at -?\d+, -?\d+, -?\d+, .+[.]$/);
  const placed = adminApp.received('item_upsert').at(-1)?.item as { title: string; carrierId?: string | null };
  expect(placed).toMatchObject({ id: itemId, title: 'widget', ...position(adminApp) });
  expect(placed.carrierId ?? null).toBeNull();
  // Back on Administration at the same entry.
  await admin.keyboard.press('Space');
  await expect(status(admin)).toHaveText(/^List items held by offline accounts/);
  await admin.keyboard.press('Escape');

  await deleteItem(admin, 'widget');
  await step(admin, adminApp, 'ArrowLeft');
  await step(admin, adminApp, 'ArrowLeft');
  expect([...keeperApp.errors, ...memberApp.errors, ...adminApp.errors, ...returningApp.errors]).toEqual([]);
});

test('Return to owner resumes one borrowed clock and notifies its owner privately', async ({ browser }) => {
  const owner = await browser.newPage(), borrower = await browser.newPage(), admin = await browser.newPage();
  const ownerApp = await watch(owner), borrowerApp = await watch(borrower), adminApp = await watch(admin);
  const media = await trackEmitterMedia(owner);
  const playing = async () => (await media()).media.filter(sound => !sound.paused && sound.duration > 0);
  await register(owner, 'stowowner');
  await login(borrower, 'helper');
  await login(admin);
  await walkTo(borrower, borrowerApp, position(ownerApp));
  await addItem(owner, 'c', 'clock');
  await expect.poll(playing).toHaveLength(1);
  await pickUp(borrower, borrowerApp, 'clock');
  const itemId = borrowerApp.sent('item_pickup').at(-1)?.itemId;
  expect(itemId).toBeTruthy();
  await borrower.close();
  await expect.poll(() => adminApp.received('item_remove').at(-1)).toMatchObject({ itemId });

  await expect.poll(playing).toHaveLength(0);
  await openHeldItem(admin, 'helper', 'stowowner', 'clock');
  await admin.keyboard.press('ArrowDown');
  await expect(status(admin)).toHaveText('Return to owner');
  await admin.keyboard.press('Enter');
  await expect(status(admin)).toHaveText('Returned clock to stowowner.');
  await expect(chatLine(owner)).toHaveText('An administrator returned clock to your inventory.');
  expect(adminApp.received('chat_message').map(row => row.message)).not.toContain('An administrator returned clock to your inventory.');
  expect(ownerApp.received('item_upsert').at(-1)?.item).toMatchObject({
    id: itemId, carrierId: ownerApp.received('welcome').at(-1)?.id,
  });
  let start: number | undefined;
  await expect.poll(async () => {
    const current = await playing();
    if (current.length !== 1) return false;
    start ??= current[0].currentTime;
    return current[0].currentTime !== start;
  }, { message: 'One clock resumes and advances after the return' }).toBe(true);
  await owner.keyboard.press('h');
  await expect(status(owner)).toHaveText('Holding 1 item. clock.');
  expect([...ownerApp.errors, ...borrowerApp.errors, ...adminApp.errors]).toEqual([]);
});
