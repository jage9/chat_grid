import { expect, type Browser, type Page } from '@playwright/test';
import { deleteItem, login, makePlaylist, position, pressUntil, register, status, chatLine, step, walkTo, watch, test } from './grid';

async function openRules(page: Page) {
  await page.keyboard.press('z');
  await expect(status(page)).toContainText('Items.');
  await page.keyboard.press('r');
  await expect(status(page)).toHaveText('Rules');
  await page.keyboard.press('Enter');
  await expect(status(page)).toHaveText(/^Rules. Add rule$/);
}

/** Earlier specs share this world and may demote tester; make tester an admin again. */
async function restoreAdmin(browser: Browser) {
  const admin = await browser.newPage();
  const adminApp = await watch(admin);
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
  // Wait for the grid to apply it, or the next login may lack admin rights.
  await expect.poll(adminApp.spoken).toContain('Set role for tester to admin.');
  await admin.close();
}

/** From the rule list's Add rule row, start a new rule draft. */
async function startRule(page: Page) {
  await page.keyboard.press('Enter');
  await expect(status(page)).toHaveText('Edit rule. Enabled, on');
}

/** Type into a rules text field from its row and wait for the accepted value. */
async function typeField(page: Page, key: string, row: RegExp, label: string, text: string) {
  await pressUntil(page, key, row);
  await page.keyboard.press('Enter');
  await expect(status(page)).toContainText(`Edit ${label}`);
  await page.keyboard.type(text);
  await page.keyboard.press('Enter');
  await expect(status(page)).toHaveText(text);
}

/** In a rule draft, add "say <text>" to the actor or to everyone nearby, optionally only if `when` compares equal, and save it. */
async function finishSayRule(page: Page, text: string, who: 'actor' | 'everyone', variable?: string, when?: { value: string; to: string }) {
  await pressUntil(page, 'a', 'Add action');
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
  await page.keyboard.press('ArrowDown');
  await expect(status(page)).toHaveText('Who, everyone');
  if (who === 'actor') {
    await page.keyboard.press('ArrowLeft');
    await expect(status(page)).toHaveText('others');
    await page.keyboard.press('ArrowLeft');
    await expect(status(page)).toHaveText('actor');
  }
  // Where reaches nobody else when only the actor reads it, so it is not offered.
  await page.keyboard.press('ArrowDown');
  await expect(status(page)).toHaveText(who === 'actor' ? 'Add condition' : 'Where, nearby');
  if (when) {
    // The action's own condition, checked just before it runs.
    await pressUntil(page, 'a', 'Add condition');
    await page.keyboard.press('Enter');
    await expect(status(page)).toHaveText(/^Condition\. Kind, /);
    await page.keyboard.press('Enter');
    await pressUntil(page, 'c', 'Compare');
    await page.keyboard.press('Enter');
    await expect(status(page)).toHaveText('Compare');
    // Either side takes a written value or placeholders, such as {actor}. To goes first: its row
    // only appears once the grid's new view has arrived, which "Compare" alone does not prove.
    await typeField(page, 't', /^To/, 'To', when.to);
    await typeField(page, 'c', /^Compare(?! as)/, 'Compare', when.value);
    await page.keyboard.press('Escape');
    await expect(status(page)).toHaveText('Action. Kind, Say');
  }
  await page.keyboard.press('Escape');
  await expect(status(page)).toHaveText('Edit rule. Add action.');
  await pressUntil(page, 's', 'Save rule');
  await page.keyboard.press('Enter');
}

test('a widget plays one playlist recording per use in the chosen order', async ({ page, browser }) => {
  const app = await watch(page);
  await login(page, 'helper');
  const press = (key: string) => page.keyboard.press(key);
  await makePlaylist(page, 'Variations');
  for (let i = 0; i < 3; i++) await press('Escape');
  await press('Shift+A');
  await expect(status(page)).toContainText('Add item.');
  await pressUntil(page, 'w', 'widget.');
  await press('Enter');
  await expect(chatLine(page)).toHaveText(/^You placed widget/);
  await openRules(page);
  await startRule(page);
  await finishSayRule(page, 'Chime.', 'everyone');
  await expect(status(page)).toContainText('When used, say to everyone nearby: Chime.');
  await press('Escape');
  await expect(page.locator('#gameCanvas')).toBeFocused();
  await press('o');
  await expect(status(page)).toHaveText(/^title[: ,]+widget[.]?$/i);
  await pressUntil(page, 'u', /^use sound[,:]/i);
  await press('Enter');
  await expect(status(page)).toContainText('Sound');
  await pressUntil(page, 'p', 'Playlists');
  await press('Enter');
  await pressUntil(page, 'v', /^Variations, 2 usable recordings/);
  await press('Enter');
  await expect(status(page)).toHaveText('Variations');
  await pressUntil(page, 'u', /^use sound selection/i);
  await press('ArrowRight');
  await expect(status(page)).toHaveText(/sequential/i);
  await press('Escape');
  await expect(page.locator('#gameCanvas')).toBeFocused();
  const peerPage = await browser.newPage();
  const peer = await watch(peerPage);
  await login(peerPage, 'tester');
  for (const url of ['/sounds/roll.ogg', '/sounds/clock.ogg']) {
    await expect(async () => {
      await press('Enter');
      await expect.poll(() => app.received('item_use_sound').at(-1)?.sound, { timeout: 1000 }).toBe(url);
    }).toPass({ timeout: 6000 });
    await expect.poll(() => peer.received('item_use_sound').at(-1)?.sound).toBe(url);
  }
  // A logout announcement can replace the item menu's status during cleanup.
  await deleteItem(page, 'widget');
  await peerPage.close();
  expect(app.errors).toEqual([]);
});

test('the Random number editor can step its minimum below zero', async ({ page }) => {
  const app = await watch(page);
  await login(page, 'helper');
  await step(page, app, 'ArrowRight');
  await step(page, app, 'ArrowRight');
  await page.keyboard.press('Shift+A');
  await pressUntil(page, 'w', 'widget.');
  await page.keyboard.press('Enter');
  await expect(chatLine(page)).toHaveText(/^You placed widget/);

  await openRules(page);
  await startRule(page);
  await pressUntil(page, 'a', 'Add action');
  await page.keyboard.press('Enter');
  await expect(status(page)).toHaveText('Action. Kind, Say');
  await page.keyboard.press('Enter');
  await pressUntil(page, 'r', 'Random number');
  await page.keyboard.press('Enter');
  await pressUntil(page, 'm', 'Minimum, 1');
  await page.keyboard.press('ArrowLeft');
  await expect(status(page)).toHaveText('0');
  await page.keyboard.press('ArrowLeft');
  await expect(status(page)).toHaveText('-1');

  await page.keyboard.press('Escape');
  await pressUntil(page, 's', 'Save rule');
  await page.keyboard.press('Enter');
  await expect(status(page)).toContainText('pick 1 from -1 to 100');
  await page.keyboard.press('Escape');
  await deleteItem(page, 'widget');
  await step(page, app, 'ArrowLeft');
  await step(page, app, 'ArrowLeft');
  expect(app.errors).toEqual([]);
});

test('a preset gains a rule from the item menu, and a rule started before another save is refused before its retry', async ({ browser }) => {
  await restoreAdmin(browser);
  const builder = await browser.newPage();
  const other = await browser.newPage();
  const app = await watch(builder);
  const otherApp = await watch(other);
  await login(builder);
  await login(other, 'helper');
  const builderStart = position(app), otherStart = position(otherApp);
  await Promise.all([walkTo(builder, app, { x: 5, y: 2 }), walkTo(other, otherApp, { x: 5, y: 2 })]);

  await builder.keyboard.press('Shift+A');
  await expect(status(builder)).toContainText('Add item.');
  await builder.keyboard.press('m');
  await expect(status(builder)).toHaveText('Magic 8-ball, preset.');
  await builder.keyboard.press('Enter');
  await expect(chatLine(builder)).toHaveText(/^You placed Magic 8-ball/);

  // The other admin starts a rule before the builder saves one.
  await openRules(other);
  await startRule(other);
  await openRules(builder);
  await startRule(builder);
  await finishSayRule(builder, 'The ball glows for ', 'actor', 'actor');
  await expect(status(builder)).toContainText('When used, say to actor: The ball glows for {actor}');

  await finishSayRule(other, 'Ask again.', 'everyone');
  await expect(status(other)).toHaveText('Item changed. Review and retry.');
  await other.keyboard.press('Enter');
  await expect(status(other)).toContainText('When used, say to everyone nearby: Ask again.');
  // Both attempts sent the same save action; the grid alone decided the first was stale.
  expect(otherApp.sent('item_interaction').filter(packet => (packet.action as { id: string }).id === 'rules.save')).toHaveLength(2);

  await builder.keyboard.press('Escape');
  await expect(builder.locator('#gameCanvas')).toBeFocused();
  // The rule list's back closes the view without an extra step.
  await builder.keyboard.press('Enter');
  await expect.poll(async () => (await app.spoken()).join(' ')).toMatch(/The ball glows for tester .*Ask again\./);

  // A variable shown in properties is listed with the item's own settings.
  // Let the 8-ball's delayed answer arrive first so it cannot cover a later reading.
  await expect.poll(async () => (await app.spoken()).some(line => line.startsWith('The 8-ball says'))).toBe(true);
  // Variables is its own item action beside Rules. The preset already shows its spaces; add a second.
  await builder.keyboard.press('z');
  await expect(status(builder)).toContainText('Items.');
  await pressUntil(builder, 'v', 'Variables');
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
  // Saving ends the editor and returns to the grid.
  await expect(builder.locator('#gameCanvas')).toBeFocused();
  await builder.keyboard.press('o');
  // The property list opens on its first row before we search it.
  await expect(status(builder)).toHaveText(/^title: Magic 8-ball/);
  await pressUntil(builder, 'v', 'var1: 0');
  // Adjusting it goes through the grid like any other setting.
  await builder.keyboard.press('ArrowRight');
  await expect(status(builder)).toHaveText('1');
  // A carried item's locks are ordinary settings; the grid confirms the change.
  await pressUntil(builder, 'l', 'Lock duplicating: off');
  await builder.keyboard.press('ArrowRight');
  await expect(status(builder)).toHaveText('on');
  expect(app.sent('item_update').at(-1)).toMatchObject({ fieldEdit: { field: 'lockDuplicate' } });
  await builder.keyboard.press('Escape');
  await deleteItem(builder, 'widget');
  await Promise.all([walkTo(builder, app, builderStart), walkTo(other, otherApp, otherStart)]);
  expect(app.errors).toEqual([]);
  expect(otherApp.errors).toEqual([]);
});

test('U runs a named action, and one edited after the menu opened is refused until reopened', async ({ browser }) => {
  await restoreAdmin(browser);
  const builder = await browser.newPage();
  const other = await browser.newPage();
  const app = await watch(builder);
  const otherApp = await watch(other);
  await login(builder);
  await login(other, 'helper');
  const builderStart = position(app), otherStart = position(otherApp);
  await Promise.all([walkTo(builder, app, { x: 6, y: 2 }), walkTo(other, otherApp, { x: 6, y: 2 })]);
  await builder.keyboard.press('Shift+A');
  await builder.keyboard.press('m');
  await expect(status(builder)).toHaveText('Magic 8-ball, preset.');
  await builder.keyboard.press('Enter');
  await expect(chatLine(builder)).toHaveText(/^You placed Magic 8-ball/);

  // The builder offers Shake, which tells the chooser something.
  await openRules(builder);
  await startRule(builder);
  await pressUntil(builder, 't', /^Trigger: /);
  await builder.keyboard.press('Enter');
  await pressUntil(builder, 'k', /^Kind, /);
  await builder.keyboard.press('Enter');
  await pressUntil(builder, 'n', 'Named action');
  await builder.keyboard.press('Enter');
  await pressUntil(builder, 'l', /^Label/);
  await builder.keyboard.press('Enter');
  await expect(status(builder)).toContainText('Edit Label');
  await builder.keyboard.type('Shake');
  await builder.keyboard.press('Enter');
  await expect.poll(async () => (await app.spoken()).at(-1)).toBe('Shake');
  await builder.keyboard.press('Escape');
  await expect(status(builder)).toHaveText('Edit rule. Trigger: When Shake is chosen.');
  await builder.keyboard.press('ArrowUp');
  await expect(status(builder)).toHaveText('Enabled, on');
  await finishSayRule(builder, 'It rattles.', 'actor');
  await expect(status(builder)).toContainText('When Shake is chosen, say to actor: It rattles.');

  // Chat lines leave the status alone, so a reopened menu can show the same text:
  // wait for its own answer before choosing from it.
  const reopenActions = async () => {
    const before = otherApp.received('item_actions_result').length;
    await other.keyboard.press('u');
    await expect.poll(() => otherApp.received('item_actions_result').length).toBeGreaterThan(before);
    await expect(status(other)).toHaveText(/^Item actions\. Shake/);
  };
  await reopenActions();
  await other.keyboard.press('Enter');
  await expect.poll(otherApp.spoken).toContain('It rattles.');

  // The menu is open again when the builder changes what Shake says.
  await reopenActions();
  // The preset's own Used rule is first; Shake is the second.
  await pressUntil(builder, '2', /^2\. /);
  await builder.keyboard.press('Enter');
  await expect(status(builder)).toContainText('Edit');
  await builder.keyboard.press('Enter');
  await expect.poll(async () => (await app.spoken()).at(-1)).toBe('Edit rule. Enabled, on');
  await pressUntil(builder, 't', /^Then: say to actor/);
  await builder.keyboard.press('Enter');
  await expect(status(builder)).toContainText('Action. Kind, Say');
  await pressUntil(builder, 't', /^Text/);
  await builder.keyboard.press('Enter');
  await expect(status(builder)).toContainText('Edit Text');
  await builder.keyboard.press('End');
  await builder.keyboard.type(' It hums.');
  await builder.keyboard.press('Enter');
  await expect.poll(async () => (await app.spoken()).at(-1)).toBe('It rattles. It hums.');
  await builder.keyboard.press('Escape');
  await expect(status(builder)).toHaveText('Edit rule. Then: say to actor: It rattles. It hums.');
  await pressUntil(builder, 's', 'Save rule');
  await builder.keyboard.press('Enter');
  await expect.poll(async () => (await app.spoken()).at(-1)).toMatch(/^Saved\. When Shake is chosen/);

  await other.keyboard.press('Enter');
  await expect.poll(otherApp.spoken).toContain('This item action has changed. Open the menu again.');
  await reopenActions();
  await other.keyboard.press('Enter');
  await expect.poll(otherApp.spoken).toContain('It rattles. It hums.');
  expect(await otherApp.spoken()).not.toContain('Loading item actions.');
  expect(otherApp.sent('item_named_action')).toHaveLength(3);
  // Leave the square as found; later specs use it.
  await builder.keyboard.press('Escape');
  await expect(builder.locator('#gameCanvas')).toBeFocused();
  await deleteItem(builder, 'widget');
  await Promise.all([walkTo(builder, app, builderStart), walkTo(other, otherApp, otherStart)]);
  expect(app.errors).toEqual([]);
  expect(otherApp.errors).toEqual([]);
});

test('an action with its own condition runs only when it holds', async ({ browser }) => {
  await restoreAdmin(browser);
  const builder = await browser.newPage();
  const app = await watch(builder);
  await login(builder);
  // A square of its own, so only this item answers Use.
  for (const _ of [1, 2, 3]) await step(builder, app, 'ArrowRight');
  await builder.keyboard.press('Shift+A');
  await builder.keyboard.press('m');
  await expect(status(builder)).toHaveText('Magic 8-ball, preset.');
  await builder.keyboard.press('Enter');
  await expect(chatLine(builder)).toHaveText(/^You placed Magic 8-ball/);

  await openRules(builder);
  await startRule(builder);
  await finishSayRule(builder, 'Welcome back, boss.', 'actor', undefined, { value: '{actor}', to: 'tester' });
  await expect.poll(async () => (await app.spoken()).at(-1)).toMatch(/say to actor: Welcome back, boss\., only if \{actor\} equals tester\.$/);
  await pressUntil(builder, 'a', 'Add rule');
  await startRule(builder);
  await finishSayRule(builder, 'Who are you?', 'actor', undefined, { value: '{actor}', to: 'stranger' });
  await expect.poll(async () => (await app.spoken()).at(-1)).toMatch(/^Saved\. .*only if \{actor\} equals stranger\.$/);
  await builder.keyboard.press('Escape');
  await expect(builder.locator('#gameCanvas')).toBeFocused();

  // Only speech after Use counts; the editor read both lines back while authoring.
  const before = (await app.spoken()).length;
  const heard = async () => (await app.spoken()).slice(before).join(' ');
  await builder.keyboard.press('Enter');
  await expect.poll(heard).toContain('Welcome back, boss.');
  // Rules run in order, so the stranger's line would follow straight after.
  await builder.waitForTimeout(500);
  expect(await heard()).not.toContain('Who are you?');
  await deleteItem(builder, 'widget');
  for (const _ of [1, 2, 3]) await step(builder, app, 'ArrowLeft');
  expect(app.errors).toEqual([]);
});

test('Choose asks the person using the item, reads the answer, and Escape stops the rule', async ({ browser }) => {
  await restoreAdmin(browser);
  const builder = await browser.newPage();
  const app = await watch(builder);
  await login(builder);
  // A square of its own, so only this item answers Use.
  await step(builder, app, 'ArrowRight');
  await step(builder, app, 'ArrowRight');
  await builder.keyboard.press('Shift+A');
  await builder.keyboard.press('m');
  await expect(status(builder)).toHaveText('Magic 8-ball, preset.');
  await builder.keyboard.press('Enter');
  await expect(chatLine(builder)).toHaveText(/^You placed Magic 8-ball/);

  // Replace the preset's answer with a question: Choose yes or no, then say it.
  await openRules(builder);
  await startRule(builder);
  await pressUntil(builder, 'a', 'Add action');
  await builder.keyboard.press('Enter');
  await expect(status(builder)).toHaveText('Action. Kind, Say');
  await builder.keyboard.press('Enter');
  await pressUntil(builder, 'c', 'Choose');
  await builder.keyboard.press('Enter');
  // The list showed Choose before Enter; reaching Question proves the action view is back.
  await typeField(builder, 'q', /^Question/, 'Question', 'OK, Shoot.');
  await builder.keyboard.press('Escape');
  await expect(status(builder)).toHaveText('Edit rule. Add action.');
  await finishSayRule(builder, 'You said {result}', 'actor');
  await expect(status(builder)).toContainText('then say to actor: You said {result}');
  await builder.keyboard.press('Escape');
  await expect(builder.locator('#gameCanvas')).toBeFocused();

  await builder.keyboard.press('Enter');
  const heardPromptCount = async () => (await app.spoken()).filter(line => line.includes('OK, Shoot. yes.')).length;
  await expect.poll(heardPromptCount).toBe(1);
  await expect(builder.locator('#chatLog li > span').filter({ hasText: 'OK, Shoot. yes.' })).toHaveCount(0);
  await builder.keyboard.press('ArrowDown');
  await expect(status(builder)).toHaveText('no');
  await builder.keyboard.press('Enter');
  await expect.poll(app.spoken).toContain('You said no');
  await expect(builder.locator('#chatLog li > span').filter({ hasText: /^You said no$/ })).toHaveCount(1);

  // Escape closes the question and nothing after it runs.
  await expect.poll(async () => (await app.spoken()).some(line => line.startsWith('The 8-ball says'))).toBe(true);
  // Let the 8-ball's 0.1 s use cooldown pass, or this use is refused.
  await builder.waitForTimeout(300);
  await builder.keyboard.press('Enter');
  await expect.poll(heardPromptCount).toBe(2);
  await builder.keyboard.press('Escape');
  await expect(builder.locator('#gameCanvas')).toBeFocused();
  await builder.waitForTimeout(500);
  expect((await app.spoken()).filter(line => /^You said (yes|no)$/.test(line))).toEqual(['You said no']);
  expect(app.sent('item_interaction').map(packet => (packet.action as { id: string }).id).filter(id => id.startsWith('prompt.')))
    .toEqual(['prompt.answer', 'prompt.cancel']);
  await deleteItem(builder, 'widget');
  await step(builder, app, 'ArrowLeft');
  await step(builder, app, 'ArrowLeft');
  expect(app.errors).toEqual([]);
});

test('Choose a library sound and play the result through rule controls', async ({ page }) => {
  const app = await watch(page);
  await login(page, 'helper');
  await step(page, app, 'ArrowRight');
  await step(page, app, 'ArrowRight');
  await page.keyboard.press('Shift+A');
  await pressUntil(page, 'w', 'widget.');
  await page.keyboard.press('Enter');
  await expect(chatLine(page)).toHaveText(/^You placed widget/);

  await openRules(page);
  await startRule(page);
  await pressUntil(page, 'a', 'Add action');
  await page.keyboard.press('Enter');
  await expect(status(page)).toHaveText('Action. Kind, Say');
  await page.keyboard.press('Enter');
  await pressUntil(page, 'c', 'Choose');
  await page.keyboard.press('Enter');
  await pressUntil(page, 'c', /^Choices from/);
  await page.keyboard.press('Enter');
  await pressUntil(page, 's', 'Sound library');
  // The highlighted choice and the grid's confirmation have the same text.
  const replies = app.received('item_interaction_result').length;
  await page.keyboard.press('Enter');
  await expect.poll(() => app.received('item_interaction_result').length).toBeGreaterThan(replies);
  await expect(status(page)).toHaveText('Sound library');
  await page.keyboard.press('Escape');
  await expect(status(page)).toHaveText('Edit rule. Add action.');

  await pressUntil(page, 'a', 'Add action');
  await page.keyboard.press('Enter');
  await expect(status(page)).toHaveText('Action. Kind, Say');
  await page.keyboard.press('Enter');
  await pressUntil(page, 'p', 'Play sound');
  await page.keyboard.press('Enter');
  await pressUntil(page, 's', /^Sound,/);
  await page.keyboard.press('Shift+F10');
  await expect(status(page)).toHaveText('Commands. Edit template.');
  await page.keyboard.press('Enter');
  await expect(status(page)).toHaveText('Edit Sound:');
  await page.locator('#gameCanvas').click({ button: 'right' });
  await expect(status(page)).toContainText('actor');
  await pressUntil(page, 'r', 'result');
  await page.keyboard.press('Enter');
  await expect(status(page)).toHaveText('result inserted.');
  await page.keyboard.press('Enter');
  await expect(status(page)).toHaveText('{result}');
  await page.keyboard.press('Escape');
  await expect(status(page)).toHaveText('Edit rule. Add action.');
  await pressUntil(page, 's', 'Save rule');
  await page.keyboard.press('Enter');
  await expect.poll(app.spoken).toContain('Saved. When used, ask to choose one from sound library, then play {result}.');
  await page.keyboard.press('Escape');
  await expect(page.locator('#gameCanvas')).toBeFocused();

  await page.keyboard.press('Enter');
  await expect(status(page)).toContainText('Choose one.');
  await pressUntil(page, 's', 'Spin');
  await page.keyboard.press('Enter');
  await expect.poll(() => app.received('item_use_sound').at(-1)?.sound).toBe('/sounds/spin.ogg');
  await deleteItem(page, 'widget');
  await step(page, app, 'ArrowLeft');
  await step(page, app, 'ArrowLeft');
  expect(app.errors).toEqual([]);
});

test('Choose offers online people through the ordinary rule editor and prompt', async ({ browser }) => {
  await restoreAdmin(browser);
  const builder = await browser.newPage();
  const peer = await browser.newPage();
  const app = await watch(builder);
  const peerApp = await watch(peer);
  await login(builder);
  const peerName = `choice${Date.now() % 100000}`;
  await register(peer, peerName);
  await step(builder, app, 'ArrowRight');
  await step(builder, app, 'ArrowRight');
  await builder.keyboard.press('Shift+A');
  await builder.keyboard.press('m');
  await expect(status(builder)).toHaveText('Magic 8-ball, preset.');
  await builder.keyboard.press('Enter');
  await expect(chatLine(builder)).toHaveText(/^You placed Magic 8-ball/);

  await openRules(builder);
  await startRule(builder);
  await pressUntil(builder, 'a', 'Add action');
  await builder.keyboard.press('Enter');
  await expect(status(builder)).toHaveText('Action. Kind, Say');
  await builder.keyboard.press('Enter');
  await pressUntil(builder, 'c', 'Choose');
  await builder.keyboard.press('Enter');
  await typeField(builder, 'q', /^Question/, 'Question', 'Who do you choose?');
  await pressUntil(builder, 'c', /^Choices from/);
  await builder.keyboard.press('Enter');
  await expect(status(builder)).toHaveText('Text list');
  await pressUntil(builder, 'o', 'Online users');
  const replies = app.received('item_interaction_result').length;
  await builder.keyboard.press('Enter');
  await expect.poll(() => app.received('item_interaction_result').length).toBeGreaterThan(replies);
  await builder.keyboard.press('Escape');
  await expect(status(builder)).toHaveText('Edit rule. Add action.');
  await finishSayRule(builder, 'Selected {result}', 'actor');
  await expect(status(builder)).toContainText('from online users');
  await builder.keyboard.press('Escape');
  await builder.keyboard.press('Enter');
  await expect(status(builder)).toHaveText(`Who do you choose? ${peerName}.`);
  const question = app.received('item_interaction_result').filter(packet =>
    (packet.view as { id?: string } | undefined)?.id === 'rules.prompt.choose').at(-1);
  const peerId = peerApp.received('welcome').at(-1)!.id;
  expect((question!.view as { rows: { id: string }[] }).rows).toMatchObject([{ id: `user:${peerId}` }]);
  await builder.keyboard.press('Enter');
  await expect.poll(app.spoken).toContain(`Selected ${peerName}`);
  expect((await app.spoken()).filter(line => line === `Selected ${peerName}`)).toHaveLength(1);
  await expect.poll(async () => (await app.spoken()).some(line => line.startsWith('The 8-ball says'))).toBe(true);
  await deleteItem(builder, 'widget');
  await step(builder, app, 'ArrowLeft');
  await step(builder, app, 'ArrowLeft');
  expect(app.errors).toEqual([]);
  expect(peerApp.errors).toEqual([]);
});

test('Choose then Move puts the selected ground item in inventory with its original ID', async ({ browser }) => {
  await restoreAdmin(browser);
  const page = await browser.newPage();
  const app = await watch(page);
  await login(page);
  await step(page, app, 'ArrowRight');
  await step(page, app, 'ArrowRight');
  await page.keyboard.press('Shift+A');
  await pressUntil(page, 'm', 'Magic 8-ball, preset.');
  await page.keyboard.press('Enter');
  await expect(chatLine(page)).toHaveText(/^You placed Magic 8-ball/);

  await openRules(page);
  await startRule(page);
  const addAction = async (key: string, name: string) => {
    await pressUntil(page, 'a', 'Add action');
    await page.keyboard.press('Enter');
    await expect(status(page)).toHaveText('Action. Kind, Say');
    await page.keyboard.press('Enter');
    await pressUntil(page, key, name);
    await page.keyboard.press('Enter');
  };
  const setOption = async (key: string, row: RegExp, optionKey: string, option: string) => {
    await pressUntil(page, key, row);
    await page.keyboard.press('Enter');
    await pressUntil(page, optionKey, option);
    const before = app.received('item_interaction_result').length;
    await page.keyboard.press('Enter');
    await expect.poll(() => app.received('item_interaction_result').length).toBeGreaterThan(before);
  };
  await addAction('c', 'Choose');
  await setOption('c', /^Choices from/, 'i', 'Items on current square');
  await page.keyboard.press('Escape');
  await expect(status(page)).toHaveText('Edit rule. Add action.');
  await addAction('m', 'Move item');
  await setOption('s', /^Source from/, 's', 'selected');
  await pressUntil(page, 'd', "Destination, The actor's inventory");
  await page.keyboard.press('Escape');
  await pressUntil(page, 's', 'Save rule');
  await page.keyboard.press('Enter');
  await expect.poll(async () => (await app.spoken()).some(line => line.startsWith('Saved.')
    && line.includes("move the selected item to the actor's inventory"))).toBe(true);
  await page.keyboard.press('Escape');
  await expect(page.locator('#gameCanvas')).toBeFocused();

  await page.keyboard.press('Shift+A');
  await pressUntil(page, 'c', 'clock.');
  await page.keyboard.press('Enter');
  await expect(chatLine(page)).toHaveText(/^You placed clock/);
  const clockId = app.received('item_action_result').at(-1)!.itemId;
  const actorId = app.received('welcome').at(-1)!.id;
  await page.keyboard.press('Enter');
  await expect(status(page)).toContainText('Select item.');
  await pressUntil(page, 'm', /^Magic 8-ball/);
  await page.keyboard.press('Enter');
  await expect(status(page)).toContainText('Choose one.');
  await pressUntil(page, 'c', /^clock,/);
  const beforeMove = app.received('item_upsert').length;
  await page.keyboard.press('Enter');
  await expect.poll(() => app.received('item_upsert').slice(beforeMove).map(packet => packet.item))
    .toContainEqual(expect.objectContaining({ id: clockId, carrierId: actorId }));
  await expect.poll(async () => (await app.spoken()).some(line => line.startsWith('The 8-ball says'))).toBe(true);

  await deleteItem(page, 'widget');
  await page.keyboard.press('Shift+D');
  await expect(chatLine(page)).toContainText('Dropped clock');
  await deleteItem(page, 'clock');
  await step(page, app, 'ArrowLeft');
  await step(page, app, 'ArrowLeft');
  expect(app.errors).toEqual([]);
});

test('a labelled action and a Go to moved ahead of it skip the actions between, and Duplicate copies an action', async ({ browser }) => {
  await restoreAdmin(browser);
  const builder = await browser.newPage();
  const app = await watch(builder);
  await login(builder);
  await step(builder, app, 'ArrowRight');
  await step(builder, app, 'ArrowRight');
  await builder.keyboard.press('Shift+A');
  await builder.keyboard.press('m');
  await expect(status(builder)).toHaveText('Magic 8-ball, preset.');
  await builder.keyboard.press('Enter');
  await expect(chatLine(builder)).toHaveText(/^You placed Magic 8-ball/);

  await openRules(builder);
  await startRule(builder);
  const addSay = async (text: string) => {
    await pressUntil(builder, 'a', 'Add action');
    await builder.keyboard.press('Enter');
    await expect(status(builder)).toHaveText('Action. Kind, Say');
    await builder.keyboard.press('ArrowDown');
    await expect(status(builder)).toHaveText('Text');
    await builder.keyboard.press('Enter');
    await expect(status(builder)).toContainText('Edit Text');
    await builder.keyboard.type(text);
    await builder.keyboard.press('Enter');
    await expect(status(builder)).toHaveText(text);
  };
  await addSay('skipped');
  await builder.keyboard.press('Escape');
  await addSay('reached');
  await typeField(builder, 'l', /^Label/, 'Label', 'end');
  await builder.keyboard.press('Escape');
  // The rule list reads the action after its label.
  await pressUntil(builder, 't', /^Then: end: say/);

  // Go to lists the rule's labels; added last, it moves to the top with Alt+Up.
  await pressUntil(builder, 'a', 'Add action');
  await builder.keyboard.press('Enter');
  await expect(status(builder)).toHaveText('Action. Kind, Say');
  await builder.keyboard.press('Enter');
  await pressUntil(builder, 'g', 'Go to');
  // The kind and its target row read alike, so wait for the action view to come back.
  const replies = app.received('item_interaction_result').length;
  await builder.keyboard.press('Enter');
  await expect.poll(() => app.received('item_interaction_result').length).toBeGreaterThan(replies);
  await builder.keyboard.press('ArrowDown');
  await expect(status(builder)).toHaveText(/^Go to/);
  await builder.keyboard.press('Enter');
  await expect(status(builder)).toHaveText('end');
  const chosen = app.received('item_interaction_result').length;
  await builder.keyboard.press('Enter');
  await expect.poll(() => app.received('item_interaction_result').length).toBeGreaterThan(chosen);
  await builder.keyboard.press('Escape');
  await pressUntil(builder, 't', 'Then: go to end');
  await builder.keyboard.press('Alt+ArrowUp');
  await expect(status(builder)).toContainText('Moved to 2.');
  await builder.keyboard.press('Alt+ArrowUp');
  await expect(status(builder)).toContainText('Moved to 1.');
  // The labelled action's context menu duplicates it, without its label, right after it.
  await pressUntil(builder, 't', /^Then: end: say/);
  await builder.keyboard.press('Shift+F10');
  await pressUntil(builder, 'd', 'Duplicate');
  await builder.keyboard.press('Enter');
  await expect(status(builder)).toContainText('Duplicated.');
  await pressUntil(builder, 's', 'Save rule');
  await builder.keyboard.press('Enter');
  await expect.poll(async () => (await app.spoken()).some(line => line.startsWith('Saved.')
    && line.includes('go to end, then say to everyone nearby: skipped, then end: say to everyone nearby: reached, then say to everyone nearby: reached'))).toBe(true);
  await builder.keyboard.press('Escape');
  await expect(builder.locator('#gameCanvas')).toBeFocused();

  // Only what the use said counts; the typed text was read back while editing.
  const before = (await app.spoken()).length;
  const said = async () => (await app.spoken()).slice(before);
  await builder.keyboard.press('Enter');
  await expect.poll(async () => (await said()).join(' ').match(/\breached\b/g)?.length ?? 0).toBe(2);
  expect((await said()).join(' ')).not.toContain('skipped');
  await deleteItem(builder, 'widget');
  await step(builder, app, 'ArrowLeft');
  await step(builder, app, 'ArrowLeft');
  expect(app.errors).toEqual([]);
});
