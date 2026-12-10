import { describe, expect, it } from 'vitest';
import { resolveGlobalCommand, resolveMainModeCommand } from './mainCommandRouter';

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

describe('cross-mode review and volume shortcuts', () => {
  it.each([
    ['Comma', 'chatPrev', 'chatFirst'],
    ['Period', 'chatNext', 'chatLast'],
    ['BracketLeft', 'bufferPrevious', 'bufferFirst'],
    ['BracketRight', 'bufferNext', 'bufferLast'],
  ] as const)('shares %s with the normal command router', (code, plain, shifted) => {
    expect(resolveGlobalCommand(code, false)).toBe(plain);
    expect(resolveGlobalCommand(code, true)).toBe(shifted);
    expect(resolveMainModeCommand(code, false)).toBe(plain);
    expect(resolveMainModeCommand(code, true)).toBe(shifted);
  });

  it.each([
    ['Equal', 'masterVolumeUp'], ['Minus', 'masterVolumeDown'],
    ['NumpadAdd', 'masterVolumeUp'], ['NumpadSubtract', 'masterVolumeDown'],
  ] as const)('allows master volume through %s', (code, command) => {
    expect(resolveGlobalCommand(code, false)).toBe(command);
  });

  it.each(['Equal', 'Minus', 'Enter', 'KeyA', 'KeyE', 'KeyW', 'KeyI', 'Escape'])
    ('keeps unrelated and effect shortcuts scoped for %s', code => {
      expect(resolveGlobalCommand(code, true)).toBeNull();
    });
});

it('opens named item actions on U and speaks connected users on Shift+U', () => {
  expect(resolveMainModeCommand('KeyU', false)).toBe('openNamedActions');
  expect(resolveMainModeCommand('KeyU', true)).toBe('speakUsers');
});
