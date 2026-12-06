import { expect, it } from 'vitest';
import { createInitialState } from './gameState';
import { replaceWorldState } from './worldState';

it('replaces committed world maps without resetting local interface or player state', () => {
  const state = createInitialState();
  state.mode = 'chat';
  state.nicknameInput = 'unsent text';
  const player = state.player;
  const items = state.items;
  replaceWorldState(state, { type: 'world_restored', items: [], structures: [], regions: [], ambiances: [], platforms: [] }, 12);
  expect(state.items).not.toBe(items);
  expect(state.player).toBe(player);
  expect(state.mode).toBe('chat');
  expect(state.nicknameInput).toBe('unsent text');
});
