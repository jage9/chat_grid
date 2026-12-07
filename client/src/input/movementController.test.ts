// @vitest-environment jsdom
import { afterEach, describe, expect, it, vi } from 'vitest';
import type { GameMode } from '../state/gameState';
import { setupKeyboardInputHandlers } from './keyboardController';
import { createMovementController } from './movementController';
import { climbCommand } from './mainCommandRouter';
import { runGridCommand } from './mainModeCommands';

afterEach(() => vi.restoreAllMocks());

function setup() {
  document.body.innerHTML = '<canvas tabindex="0"></canvas><button>Other control</button><div class="hidden"></div><dialog></dialog>';
  const canvas = document.querySelector('canvas')!;
  const other = document.querySelector('button')!;
  const state = {
    session: { running: true }, mode: 'normal' as GameMode,
    keysPressed: {} as Record<string, boolean>,
    nicknameInput: '', cursorPos: 0,
  };
  let now = 1000;
  let granted = true;
  let policy = { walkMs: 200, climbUpMs: 1000, climbDownMs: 1000 };
  const send = vi.fn();
  const denied = vi.fn();
  const input = createMovementController({
    state, send, now: () => now,
    blocked: () => !state.session.running || state.mode !== 'normal',
    hasMovementFocus: () => document.activeElement === canvas,
    policy: () => policy,
    fallbackInterval: () => 200, relativeToFacing: () => false, canClimb: () => granted,
  });
  const listeners = vi.spyOn(document, 'addEventListener');
  const windowListeners = vi.spyOn(window, 'addEventListener');
  setupKeyboardInputHandlers({
    dom: { canvas, settingsButton: other, settingsModal: document.querySelector('div')!, mobileCommandDialog: document.querySelector('dialog')! },
    state, handleModeInput: vi.fn(), isTextEditingMode: () => false,
    closeSettings: vi.fn(), hasBlockedArrowTeleport: () => false,
    canOpenCommandPaletteInMode: () => false, openCommandPalette: vi.fn(), onPointerContextMenu: vi.fn(),
    getModeKeyUpTarget: () => null, onModeKeyUp: vi.fn(), onReleaseAllKeys: input.clear,
    onClimbKeyDown: direction => {
      const command = climbCommand[direction];
      runGridCommand({ [command]: granted ? true : 'Climbing disabled.' }, command, () => input.requestClimb(direction), denied);
    },
    pasteIntoActiveTextInput: () => false, updateStatus: vi.fn(), setReplaceTextOnNextType: vi.fn(),
  });
  canvas.focus();
  return {
    state, send, denied, input, canvas, other,
    at: (value: number) => { now = value; },
    grant: (value: boolean) => { granted = value; },
    policy: (value: typeof policy) => { policy = value; },
    key: (type: 'keydown' | 'keyup', code: string, repeat = false) => {
      canvas.dispatchEvent(new KeyboardEvent(type, { code, key: code, repeat, bubbles: true, cancelable: true }));
    },
    cleanup: () => {
      for (const [type, listener, options] of listeners.mock.calls) document.removeEventListener(type, listener, options);
      for (const [type, listener, options] of windowListeners.mock.calls) window.removeEventListener(type, listener, options);
    },
  };
}

describe('climb key delivery through keyboard input and movement cadence', () => {
  it.each(['PageUp', 'PageDown'])('sends a short %s tap once before its release or the next frame', code => {
    const t = setup();
    try {
      t.key('keydown', code);
      t.key('keyup', code);
      t.at(2000); t.input.update();
      expect(t.send.mock.calls).toEqual([[{ type: 'climb', direction: code === 'PageUp' ? 'up' : 'down' }]]);
    } finally { t.cleanup(); }
  });

  it('retains a released tap after walking until the grid cadence permits a climb', () => {
    const t = setup();
    try {
      t.key('keydown', 'ArrowRight'); t.input.update(); t.key('keyup', 'ArrowRight');
      t.at(1050); t.key('keydown', 'PageUp'); t.key('keyup', 'PageUp');
      t.at(1199); t.input.update();
      expect(t.send).toHaveBeenCalledTimes(1);
      t.at(1200); t.input.update();
      expect(t.send.mock.calls).toEqual([
        [{ type: 'move', dx: 1, dy: 0, relativeToFacing: false }],
        [{ type: 'climb', direction: 'up' }],
      ]);
      t.at(3000); t.input.update();
      expect(t.send).toHaveBeenCalledTimes(2);
    } finally { t.cleanup(); }
  });

  it('repeats held Page keys at the projected cadence and stops on release', () => {
    const t = setup();
    try {
      t.key('keydown', 'PageUp');
      t.at(1150); t.key('keydown', 'PageUp', true); t.input.update();
      t.at(1999); t.input.update();
      expect(t.send).toHaveBeenCalledTimes(1);
      t.at(2000); t.input.update();
      expect(t.send).toHaveBeenCalledTimes(2);
      t.key('keyup', 'PageUp'); t.at(3000); t.input.update();
      expect(t.send).toHaveBeenCalledTimes(2);
    } finally { t.cleanup(); }
  });

  it('applies the shared command denial to a keyboard climb before queueing it', () => {
    const t = setup();
    try {
      t.grant(false);
      t.key('keydown', 'PageUp');
      t.key('keyup', 'PageUp');
      expect(t.denied).toHaveBeenCalledExactlyOnceWith('Climbing disabled.');
      t.grant(true);
      t.at(3000); t.input.update();
      expect(t.send).not.toHaveBeenCalled();
    } finally { t.cleanup(); }
  });

  it('retains the previous slow surface deadline when the next climb is faster', () => {
    const t = setup();
    try {
      t.policy({ walkMs: 1000, climbUpMs: 100, climbDownMs: 100 });
      t.key('keydown', 'ArrowRight'); t.input.update(); t.key('keyup', 'ArrowRight');
      t.at(1050); t.key('keydown', 'PageUp'); t.key('keyup', 'PageUp');
      t.at(1999); t.input.update();
      expect(t.send).toHaveBeenCalledTimes(1);
      t.at(2000); t.input.update();
      expect(t.send).toHaveBeenLastCalledWith({ type: 'climb', direction: 'up' });
    } finally { t.cleanup(); }
  });

  it('cancels a queued climb when opposite Page keys are held and preserves walking', () => {
    const t = setup();
    try {
      t.key('keydown', 'ArrowRight'); t.input.update(); t.key('keyup', 'ArrowRight'); t.send.mockClear();
      t.at(1050); t.key('keydown', 'PageUp'); t.key('keydown', 'PageDown');
      t.key('keydown', 'ArrowRight'); t.at(2000); t.input.update();
      expect(t.send).toHaveBeenCalledOnce();
      expect(t.send).toHaveBeenLastCalledWith({ type: 'move', dx: 1, dy: 0, relativeToFacing: false });
      t.key('keyup', 'ArrowRight'); t.key('keyup', 'PageUp'); t.key('keyup', 'PageDown');
      t.at(3000); t.input.update();
      expect(t.send).toHaveBeenCalledOnce();
    } finally { t.cleanup(); }
  });

  it.each(['focus', 'menu', 'disconnect', 'grant'])('cancels a deferred tap after %s changes', reason => {
    const t = setup();
    try {
      t.key('keydown', 'ArrowRight'); t.input.update(); t.key('keyup', 'ArrowRight'); t.send.mockClear();
      t.at(1050); t.key('keydown', 'PageUp'); t.key('keyup', 'PageUp');
      if (reason === 'focus') { t.other.focus(); t.canvas.focus(); }
      if (reason === 'menu') t.state.mode = 'listItems';
      if (reason === 'disconnect') { t.state.session.running = false; t.input.clear(); }
      if (reason === 'grant') t.grant(false);
      t.at(2000); t.input.update();
      t.state.mode = 'normal'; t.state.session.running = true; t.grant(true);
      t.at(3000); t.input.update();
      expect(t.send).not.toHaveBeenCalled();
    } finally { t.cleanup(); }
  });

  it('keeps Page keys started in a menu disarmed after returning to the grid', () => {
    const t = setup();
    try {
      t.state.mode = 'listItems'; t.key('keydown', 'PageUp');
      t.state.mode = 'normal'; t.key('keydown', 'PageUp', true); t.input.update();
      expect(t.send).not.toHaveBeenCalled();
      t.key('keyup', 'PageUp'); t.key('keydown', 'PageUp');
      expect(t.send).toHaveBeenCalledOnce();
    } finally { t.cleanup(); }
  });

  it('drops the pending tap and previous deadline when the grid session resets', () => {
    const t = setup();
    try {
      t.key('keydown', 'PageUp'); t.key('keyup', 'PageUp'); t.send.mockClear();
      t.at(1050); t.key('keydown', 'PageUp'); t.key('keyup', 'PageUp');
      t.input.reset();
      t.policy({ walkMs: 100, climbUpMs: 100, climbDownMs: 100 });
      t.key('keydown', 'PageDown'); t.key('keyup', 'PageDown');
      expect(t.send).toHaveBeenCalledOnce();
      expect(t.send).toHaveBeenLastCalledWith({ type: 'climb', direction: 'down' });
      t.at(3000); t.input.update();
      expect(t.send).toHaveBeenCalledOnce();
    } finally { t.cleanup(); }
  });
});
