import { expect, it } from 'vitest';
import { InterfaceState } from './interfaceState';

it('keeps one device-owned held key view through releases and navigation reset', () => {
  const ui = new InterfaceState();
  const keys = ui.keysPressed;
  ui.setDraft('Unsaved draft', 7);
  ui.mode = 'chat';
  ui.setKeyPressed('ArrowUp', true);
  ui.setKeyPressed('Enter', true);
  ui.releaseKeys(['ArrowUp']);
  expect(keys).toEqual({ ArrowUp: false, Enter: true });

  ui.resetNavigation();
  expect(ui.mode).toBe('normal');
  expect(ui.keysPressed).toBe(keys);
  expect(keys).toEqual({});
  expect(ui.nicknameInput).toBe('Unsaved draft');
  expect(ui.cursorPos).toBe(7);
});

it('derives blink from the device clock without writing draft state', () => {
  const ui = new InterfaceState();
  ui.setDraft('a😀b');
  expect(ui.cursorPos).toBe(4);
  expect(ui.isCursorVisible(499)).toBe(true);
  expect(ui.isCursorVisible(500)).toBe(false);
  expect(ui.isCursorVisible(1000)).toBe(true);
  expect(ui.nicknameInput).toBe('a😀b');
});
