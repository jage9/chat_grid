import { expect, test, type Page } from '@playwright/test';
import { login, status, watch } from './grid';

async function openRules(page: Page) {
  await page.keyboard.press('z');
  await expect(status(page)).toContainText('Items.');
  await page.keyboard.press('r');
  await expect(status(page)).toHaveText('Rules');
  await page.keyboard.press('Enter');
  await expect(status(page)).toHaveText('Rules. Add rule');
}

/** From the rule list's Add rule row, build "when used, say <text>" and save it. */
async function addSayRule(page: Page, text: string) {
  await page.keyboard.press('Enter');
  await expect(status(page)).toHaveText('Edit rule. Enabled, on');
  for (const _ of [1, 2, 3]) await page.keyboard.press('ArrowDown');
  await expect(status(page)).toHaveText('Add action');
  await page.keyboard.press('Enter');
  await expect(status(page)).toHaveText('Action. Kind, Say');
  await page.keyboard.press('ArrowDown');
  await page.keyboard.press('Enter');
  await page.keyboard.type(text);
  await page.keyboard.press('Enter');
  await expect(status(page)).toHaveText(`Text, ${text}`);
  await page.keyboard.press('Escape');
  for (const _ of [1, 2, 3]) await page.keyboard.press('ArrowDown');
  await expect(status(page)).toHaveText('Save rule');
  await page.keyboard.press('Enter');
}

test('a preset gains a rule from the item menu, and a stale rule list is refused before its retry', async ({ browser }) => {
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
  await expect(status(builder)).toHaveText(/^You placed Magic 8-ball [(]wheel[)]/);

  // The other admin opens the list before the builder's change.
  await openRules(other);
  await openRules(builder);
  await addSayRule(builder, 'The ball glows.');
  await expect(status(builder)).toContainText('When used, say to nearby: The ball glows.');

  await addSayRule(other, 'Ask again.');
  await expect(status(other)).toHaveText('Item changed. Review and retry.');
  await other.keyboard.press('Enter');
  await expect(status(other)).toContainText('When used, say to nearby: Ask again.');
  const saves = otherApp.sent('item_rules_authoring').filter(packet => packet.action === 'save');
  expect(saves.map(packet => packet.expectedRevision)).toEqual([saves[0].expectedRevision, expect.not.stringMatching(String(saves[0].expectedRevision))]);

  await builder.keyboard.press('Escape');
  await expect(builder.locator('#gameCanvas')).toBeFocused();
  await builder.keyboard.press('Enter');
  await expect.poll(app.spoken).toEqual(expect.arrayContaining(['The ball glows.', 'Ask again.']));
  expect(app.errors).toEqual([]);
  expect(otherApp.errors).toEqual([]);
});
