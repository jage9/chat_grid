import { expect, it } from 'vitest';
import { formatCommandMenuLabel, formatMenuOpening, orderedMoveAction, orderedMoveShortcut } from './commandTypes';
import { describeCharacter } from './textInput';

it('formats menu questions and selected options with sentence punctuation once', () => {
  expect(formatMenuOpening('OK, Shoot.', 'Rock')).toBe('OK, Shoot. Rock.');
  expect(formatMenuOpening(' Choose? ', ' Paper! ')).toBe('Choose? Paper!');
  expect(formatMenuOpening('Notes', '')).toBe('Notes.');
});

it('speaks shared punctuation names without changing ordinary shortcut labels', () => {
  expect(formatCommandMenuLabel({ label: 'Open chat', shortcut: '/' })).toBe('Open chat: slash');
  expect(formatCommandMenuLabel({ label: 'First message', shortcut: 'Shift+,' })).toBe('First message: Shift+comma');
  expect(formatCommandMenuLabel({ label: 'Add item', shortcut: 'Shift+A' })).toBe('Add item: Shift+A');
  expect(describeCharacter('__proto__')).toBe('__proto__');
});

it('labels every ordered list move action with the same Alt arrow shortcut', () => {
  expect(['up', 'down', 'earlier', 'remove'].map(id => formatCommandMenuLabel({ label: 'Move', shortcut: orderedMoveShortcut(id) })))
    .toEqual(['Move: Alt Up Arrow', 'Move: Alt Down Arrow', 'Move', 'Move']);
});

it('matches Alt arrows to the offered up and down actions only', () => {
  const up = { id: 'up' }, actions = [up, { id: 'remove' }];
  const alt = (code: string) => ({ code, altKey: true });
  expect(orderedMoveAction(alt('ArrowUp'), actions, true)).toBe(up);
  // At the end of the list, or for a single entry, the grid offers no move that way.
  expect(orderedMoveAction(alt('ArrowDown'), actions, true)).toBe('blocked');
  expect(orderedMoveAction(alt('ArrowDown'), [{ id: 'later' }], false)).toBe('ignored');
  expect(orderedMoveAction({ code: 'ArrowUp', altKey: false }, actions, true)).toBeNull();
});
