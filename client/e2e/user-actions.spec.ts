import { expect, type Page } from '@playwright/test';
import { register, position, pressUntil, status, walkTo, watch, test } from './grid';

async function openPeerActions(page: Page, nickname: string) {
  await page.keyboard.press('Shift+L');
  await expect(status(page)).toHaveText(/^\d+ users?\. /);
  await pressUntil(page, nickname[0], new RegExp(`^${nickname},`, 'i'));
  await page.keyboard.press('Shift+F10');
  await expect(status(page)).toContainText('User actions');
  await pressUntil(page, 't', 'Teleport');
}

test('user action targets the selected peer and rechecks teleport eligibility', async ({ browser }) => {
  const actorPage = await browser.newPage();
  const peerPage = await browser.newPage();
  const actor = await watch(actorPage);
  const peer = await watch(peerPage);
  const nickname = 'context-peer';
  await register(actorPage, 'context-actor');
  await register(peerPage, nickname);

  await walkTo(actorPage, actor, { x: 5, y: 3 });
  await walkTo(peerPage, peer, { x: 7, y: 3 });

  await openPeerActions(actorPage, nickname);
  const beforeActions = actor.sent('context_action').length;
  const actorBeforeDeniedTeleport = position(actor);

  // Keep the actor's menu open while the grid's eligibility changes.
  await walkTo(peerPage, peer, { x: 5, y: 3 });
  await actorPage.keyboard.press('Enter');
  await expect.poll(() => actor.sent('context_action').length).toBe(beforeActions + 1);
  const denied = actor.sent('context_action').at(-1)!;
  expect(denied).toMatchObject({ targetKind: 'user', targetId: peer.received('welcome').at(-1)?.id, action: { id: 'teleport' } });
  await expect.poll(() => actor.received('context_action_result').find(packet => packet.requestId === denied.requestId)).toMatchObject({ ok: false });
  await expect(status(actorPage)).toContainText('Already here.');
  expect(position(actor)).toEqual(actorBeforeDeniedTeleport);

  await walkTo(peerPage, peer, { x: 7, y: 3 });
  await actorPage.keyboard.press('Enter');
  await expect.poll(() => actor.sent('context_action').length).toBe(beforeActions + 2);
  const succeeded = actor.sent('context_action').at(-1)!;
  expect(succeeded).toMatchObject({ targetKind: 'user', targetId: peer.received('welcome').at(-1)?.id, action: { id: 'teleport' } });
  await expect.poll(() => actor.received('context_action_result').find(packet => packet.requestId === succeeded.requestId)).toMatchObject({ ok: true });
  await expect.poll(() => position(actor)).toEqual(position(peer));

  expect(actor.errors).toEqual([]);
  expect(peer.errors).toEqual([]);
});
