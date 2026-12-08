import { expect, test, type Browser, type Page } from '@playwright/test';
import { login, pressUntil, status, watch } from './grid';

async function openRules(page: Page) {
  await page.keyboard.press('z');
  await expect(status(page)).toContainText('Items.');
  await page.keyboard.press('r');
  await expect(status(page)).toHaveText('Rules');
  await page.keyboard.press('Enter');
  await expect(status(page)).toHaveText(/^Rules for Magic 8-ball. Add rule$/);
}

/** Earlier specs share this world and may demote tester; make tester an admin again. */
async function restoreAdmin(browser: Browser) {
  const admin = await browser.newPage();
  await login(admin, 'helper');
  await admin.keyboard.press('Shift+Z');
  await admin.keyboard.press('c');
  await admin.keyboard.press('Enter');
  await expect(status(admin)).toContainText('Users.');
  await admin.keyboard.press('t');
  await expect(status(admin)).toHaveText(/^tester, /);
  await admin.keyboard.press('Enter');
  await expect(status(admin)).toContainText('Roles.');
  await admin.keyboard.press('a');
  await expect(status(admin)).toHaveText('admin');
  await admin.keyboard.press('Enter');
  await expect(status(admin)).not.toHaveText('admin');
  await admin.close();
}

/** From the rule list's Add rule row, start a new rule draft. */
async function startRule(page: Page) {
  await page.keyboard.press('Enter');
  await expect(status(page)).toHaveText('Edit rule. Enabled, on');
}

/** In a new rule draft, add "say <text>" and save it. */
async function finishSayRule(page: Page, text: string, variable?: string) {
  for (const _ of [1, 2, 3]) await page.keyboard.press('ArrowDown');
  await expect(status(page)).toHaveText('Add action');
  await page.keyboard.press('Enter');
  await expect(status(page)).toHaveText('Action. Kind, Say');
  await page.keyboard.press('ArrowDown');
  await expect(status(page)).toHaveText('Text');
  await page.keyboard.press('Enter');
  await expect(status(page)).toContainText('Edit Text');
  await page.keyboard.type(text);
  let saved = text;
  if (variable) {
    // Right-clicking the text field opens its variables.
    await page.locator('#gameCanvas').click({ button: 'right' });
    await expect(status(page)).toContainText('actor');
    await page.keyboard.press('Enter');
    await expect(status(page)).toHaveText(`${variable} inserted.`);
    saved += `{${variable}}`;
  }
  await page.keyboard.press('Enter');
  await expect(status(page)).toHaveText(saved);
  await page.keyboard.press('Escape');
  await expect(status(page)).toHaveText('Add action');
  for (const _ of [1, 2]) await page.keyboard.press('ArrowDown');
  await expect(status(page)).toHaveText('Save rule');
  await page.keyboard.press('Enter');
}

test('a preset gains a rule from the item menu, and a rule started before another save is refused before its retry', async ({ browser }) => {
  await restoreAdmin(browser);
  const builder = await browser.newPage();
  const other = await browser.newPage();
  const app = await watch(builder);
  const otherApp = await watch(other);
  await login(builder);
  await login(other, 'helper');

  await builder.keyboard.press('Shift+A');
  await expect(status(builder)).toContainText('Add item.');
  await builder.keyboard.press('m');
  await expect(status(builder)).toHaveText('Magic 8-ball, preset.');
  await builder.keyboard.press('Enter');
  await expect(status(builder)).toHaveText(/^You placed Magic 8-ball/);

  // Use text offers the same variables from its command menu.
  await builder.keyboard.press('o');
  await pressUntil(builder, 'u', /^Use text [(]you[)]/);
  await builder.keyboard.press('Enter');
  await expect(status(builder)).toContainText('Edit Use text (you)');
  await builder.keyboard.press('End');
  await builder.keyboard.press('Shift+F10');
  await expect(status(builder)).toContainText('Variables');
  await builder.keyboard.press('Enter');
  await expect(status(builder)).toHaveText('actor inserted.');
  await builder.keyboard.press('Escape');
  await builder.keyboard.press('Escape');
  await expect(builder.locator('#gameCanvas')).toBeFocused();

  // The other admin starts a rule before the builder saves one.
  await openRules(other);
  await startRule(other);
  await openRules(builder);
  await startRule(builder);
  await finishSayRule(builder, 'The ball glows for ', 'actor');
  await expect(status(builder)).toContainText('When used, say to nearby: The ball glows for {actor}');

  await finishSayRule(other, 'Ask again.');
  await expect(status(other)).toHaveText('Item changed. Review and retry.');
  await other.keyboard.press('Enter');
  await expect(status(other)).toContainText('When used, say to nearby: Ask again.');
  // Both attempts sent the same save action; the grid alone decided the first was stale.
  expect(otherApp.sent('item_interaction').filter(packet => (packet.action as { id: string }).id === 'rules.save')).toHaveLength(2);

  await builder.keyboard.press('Escape');
  await expect(builder.locator('#gameCanvas')).toBeFocused();
  // The rule list's back closes the view without an extra step.
  await builder.keyboard.press('Enter');
  await expect.poll(app.spoken).toEqual(expect.arrayContaining(['The ball glows for tester', 'Ask again.']));

  // A variable shown in properties is listed with the item's own settings.
  // Let the 8-ball's delayed answer arrive first so it cannot cover a later reading.
  await expect.poll(async () => (await app.spoken()).some(line => line.startsWith('The 8-ball says'))).toBe(true);
  await openRules(builder);
  // The preset already shows its spaces; add a second variable beside them.
  await pressUntil(builder, 'v', /^Variables, 1$/);
  await builder.keyboard.press('Enter');
  await expect(status(builder)).toHaveText(/^Variables\. spaces, text/);
  await pressUntil(builder, 'a', 'Add variable');
  await builder.keyboard.press('Enter');
  await expect(status(builder)).toHaveText(/^Variable\. /);
  await pressUntil(builder, 's', 'Show in properties, off');
  await builder.keyboard.press('ArrowRight');
  await expect(status(builder)).toHaveText('on');
  await builder.keyboard.press('Escape');
  await pressUntil(builder, 's', 'Save variables');
  await builder.keyboard.press('Enter');
  await expect(status(builder)).toHaveText('Variables saved.');
  await builder.keyboard.press('Escape');
  await expect(builder.locator('#gameCanvas')).toBeFocused();
  await builder.keyboard.press('o');
  // The property list opens on its first row before we search it.
  await expect(status(builder)).toHaveText(/^title: Magic 8-ball/);
  await pressUntil(builder, 'v', 'var1: 0');
  // Adjusting it goes through the grid like any other setting.
  await builder.keyboard.press('ArrowRight');
  await expect(status(builder)).toHaveText('1');
  expect(app.errors).toEqual([]);
  expect(otherApp.errors).toEqual([]);
});
