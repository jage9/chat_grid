import { expect, it } from 'vitest';
import { createInitialState } from './gameState';
import { applyPlayerPlacement } from './playerState';
import { replaceSessionProjection } from './sessionState';
import { incomingMessageSchema } from '../network/protocol';

it('allocates independent owned collections and local drafts for each session', () => {
  const first = createInitialState();
  const second = createInitialState();
  first.keysPressed.ArrowUp = true;
  first.selectedItemIds.push('item');
  first.serverCapabilities.push('builder');
  first.player.x = 1;
  expect(second.keysPressed).toEqual({});
  expect(second.selectedItemIds).toEqual([]);
  expect(second.serverCapabilities).toEqual([]);
  expect(second.player.x).toBe(20);
});

it('applies an accepted pose while preserving identity and local movement timing', () => {
  const { player } = createInitialState();
  player.id = 'self';
  player.lastMoveTime = 123;
  const changes = applyPlayerPlacement(player, {
    x: 2, y: 3, z: 40, facingDeg: 90, acousticZoneId: 'elevator:car',
  });
  expect(changes).toEqual({ positionChanged: true, facingChanged: true, floorChanged: true, zoneChanged: true });
  expect(player.id).toBe('self');
  expect(player.lastMoveTime).toBe(123);
  expect(player.ridingTravelatorId).toBeNull();
  expect(applyPlayerPlacement(player, player)).toEqual({ positionChanged: false, facingChanged: false, floorChanged: false, zoneChanged: false });
});

it('replaces session offers on reconnect without clearing local text or held input', () => {
  const state = createInitialState();
  state.commandAccess = { addItem: true };
  state.serverCapabilities = ['old-grid'];
  state.nicknameInput = 'draft';
  state.keysPressed.ArrowUp = true;
  const packet = incomingMessageSchema.parse({
    type: 'welcome', id: 'self', users: [],
    player: { id: 'self', nickname: 'Walker', x: 0, y: 0, z: 0, facingDeg: 0, acousticZoneId: 'floor:0' },
  });
  if (packet.type !== 'welcome') throw new Error('Expected welcome');
  replaceSessionProjection(state, packet);
  expect(state.commandAccess).toBeUndefined();
  expect(state.serverCapabilities).toEqual([]);
  expect(state.builderCatalog).toEqual({});
  expect(state.nicknameInput).toBe('draft');
  expect(state.keysPressed.ArrowUp).toBe(true);
});
