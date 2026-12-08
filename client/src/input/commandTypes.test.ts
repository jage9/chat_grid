import { expect, it } from 'vitest';
import { formatCommandMenuLabel, orderedMoveShortcut } from './commandTypes';
import { describeCharacter } from './textInput';

it('speaks shared punctuation names without changing ordinary shortcut labels', () => {
  expect(formatCommandMenuLabel({ label: 'Open chat', shortcut: '/' })).toBe('Open chat: slash');
  expect(formatCommandMenuLabel({ label: 'First message', shortcut: 'Shift+,' })).toBe('First message: Shift+comma');
  expect(formatCommandMenuLabel({ label: 'Add item', shortcut: 'Shift+A' })).toBe('Add item: Shift+A');
  expect(describeCharacter('__proto__')).toBe('__proto__');
});

it('labels every ordered list move action with the same Alt arrow shortcut', () => {
  expect(['up', 'earlier', 'down', 'later', 'remove'].map(id => formatCommandMenuLabel({ label: 'Move', shortcut: orderedMoveShortcut(id) })))
    .toEqual(['Move: Alt Up Arrow', 'Move: Alt Up Arrow', 'Move: Alt Down Arrow', 'Move: Alt Down Arrow', 'Move']);
});
