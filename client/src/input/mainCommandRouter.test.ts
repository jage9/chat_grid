import { describe, expect, it } from 'vitest';
import { resolveMainModeCommand } from './mainCommandRouter';

describe('walking and shifted authoring shortcuts', () => {
  it.each([
    ['KeyA', 'addItem'],
    ['KeyD', 'pickupDropItem'],
    ['KeyW', 'openWorldBuilder'],
  ] as const)('reserves plain %s for walking and requires Shift for %s', (code, command) => {
    expect(resolveMainModeCommand(code, false)).toBeNull();
    expect(resolveMainModeCommand(code, true)).toBe(command);
  });
  it('leaves S available for walking', () => {
    expect(resolveMainModeCommand('KeyS', false)).toBeNull();
  });
});

it('opens named item actions on U and speaks connected users on Shift+U', () => {
  expect(resolveMainModeCommand('KeyU', false)).toBe('openNamedActions');
  expect(resolveMainModeCommand('KeyU', true)).toBe('speakUsers');
});
