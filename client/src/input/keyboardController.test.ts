// @vitest-environment jsdom
import { afterEach, describe, expect, it, vi } from 'vitest';
import { setupKeyboardInputHandlers } from './keyboardController';
import { InterfaceState, type GameMode } from '../state/interfaceState';

afterEach(() => vi.restoreAllMocks());

function setUpKeyboardDom() {
  document.body.innerHTML = `
    <button id="settings">Settings</button>
    <div class="hidden" role="dialog"><button>Close</button></div>
    <dialog><button>Close</button></dialog>
    <canvas tabindex="0"></canvas>
    <input aria-label="Username">
  `;
  return {
    settingsButton: document.querySelector<HTMLButtonElement>('#settings')!,
    settingsModal: document.querySelector('div')!,
    mobileCommandDialog: document.querySelector('dialog')!,
    canvas: document.querySelector('canvas')!,
  };
}

describe('cross-mode shortcuts', () => {
  it('dispatches global input once without changing the active mode or draft, and preserves text and browser input', () => {
    const dom = setUpKeyboardDom();
    const state = new InterfaceState();
    state.mode = 'commandPalette';
    state.setDraft('unfinished');
    const handleModeInput = vi.fn();
    const onModeKeyUp = vi.fn();
    const handleGlobalInput = vi.fn((input: { code: string }) => input.code === 'Comma');
    const listeners = vi.spyOn(document, 'addEventListener');
    const windowListeners = vi.spyOn(window, 'addEventListener');
    setupKeyboardInputHandlers({
      dom, ui: state, isRunning: () => true, handleModeInput, handleGlobalInput, onModeKeyUp,
      getTextEntry: () => state.mode === 'doorKeypad' ? { secret: true } : state.mode === 'chat' ? {} : null,
      closeSettings: vi.fn(), hasBlockedArrowTeleport: () => false,
      canOpenCommandPaletteInMode: () => false, openCommandPalette: vi.fn(),
      onPointerContextMenu: vi.fn(), getModeKeyUpTarget: () => 'pianoUse', onReleaseAllKeys: vi.fn(),
      pasteIntoActiveTextInput: () => false, updateStatus: vi.fn(), setReplaceTextOnNextType: vi.fn(),
    });
    const key = (type: string, code = 'Comma', options: KeyboardEventInit = {}) =>
      document.activeElement!.dispatchEvent(new KeyboardEvent(type, {
        bubbles: true, cancelable: true, code, key: ',', ...options,
      }));
    try {
      dom.canvas.focus();
      const modes: GameMode[] = ['normal', 'commandPalette', 'itemManageOptions', 'worldBuilder', 'itemProperties', 'effectSelect', 'optionSelect', 'confirmYesNo', 'pianoUse', 'itemInteraction'];
      for (const mode of modes) {
        state.mode = mode;
        expect(key('keydown')).toBe(false);
        key('keyup');
        expect(state.mode).toBe(mode);
      }
      expect(handleGlobalInput).toHaveBeenCalledTimes(modes.length);
      expect(handleModeInput).not.toHaveBeenCalled();
      expect(onModeKeyUp).not.toHaveBeenCalled();
      state.mode = 'commandPalette';
      expect(state.nicknameInput).toBe('unfinished');
      expect(document.activeElement).toBe(dom.canvas);

      handleGlobalInput.mockClear();
      for (const options of [{ ctrlKey: true }, { metaKey: true }, { altKey: true }, { modifierAltGraph: true }, { isComposing: true }]) {
        key('keydown', 'Comma', options);
      }
      document.querySelector('input')!.focus();
      expect(key('keydown')).toBe(true);
      expect(handleGlobalInput).not.toHaveBeenCalled();
      expect(handleModeInput).not.toHaveBeenCalled();

      dom.canvas.focus();
      for (const modal of [dom.settingsModal, dom.mobileCommandDialog]) {
        dom.settingsModal.classList.toggle('hidden', modal !== dom.settingsModal);
        dom.mobileCommandDialog.open = modal === dom.mobileCommandDialog;
        expect(key('keydown')).toBe(true);
      }
      dom.settingsModal.classList.add('hidden');
      dom.mobileCommandDialog.open = false;
      expect(handleGlobalInput).not.toHaveBeenCalled();
      expect(handleModeInput).not.toHaveBeenCalled();

      dom.canvas.focus();
      state.mode = 'doorKeypad';
      handleModeInput.mockClear();
      key('keydown', 'KeyX', { ctrlKey: true });
      expect(state.nicknameInput).toBe('unfinished');
      expect(handleModeInput).not.toHaveBeenCalled();
      key('keydown');
      expect(handleGlobalInput).not.toHaveBeenCalled();

      state.mode = 'chat';
      key('keydown');
      expect(handleGlobalInput).not.toHaveBeenCalled();
      expect(handleModeInput).toHaveBeenCalledWith(expect.objectContaining({ code: 'Comma', key: ',' }));
      handleModeInput.mockClear();
      key('keydown', 'Comma', { modifierAltGraph: true });
      expect(handleModeInput).toHaveBeenCalledWith(expect.objectContaining({ code: 'Comma', key: ',' }));
      state.mode = 'commandPalette';
      handleModeInput.mockClear();
      key('keydown', 'KeyE');
      expect(handleModeInput).toHaveBeenCalledOnce();
    } finally {
      for (const [type, listener, options] of listeners.mock.calls) document.removeEventListener(type, listener, options);
      for (const [type, listener, options] of windowListeners.mock.calls) window.removeEventListener(type, listener, options);
    }
  });
});

describe('page focus shortcuts', () => {
  it('focuses the connected grid or Settings without forwarding game keys or activating the button', () => {
    const dom = setUpKeyboardDom();
    const input = document.querySelector('input')!;
    const state = Object.assign(new InterfaceState(), { running: false });
    state.mode = 'chat';
    const handleModeInput = vi.fn();
    const onModeKeyUp = vi.fn();
    const openSettings = vi.fn();
    dom.settingsButton.addEventListener('click', openSettings);
    const listeners = vi.spyOn(document, 'addEventListener');
    const windowListeners = vi.spyOn(window, 'addEventListener');
    setupKeyboardInputHandlers({
      dom, ui: state, isRunning: () => state.running, handleModeInput, onModeKeyUp,
      getTextEntry: () => ({}),
      closeSettings: vi.fn(), hasBlockedArrowTeleport: () => false,
      canOpenCommandPaletteInMode: () => false, openCommandPalette: vi.fn(),
      onPointerContextMenu: vi.fn(), getModeKeyUpTarget: () => 'pianoUse', onReleaseAllKeys: vi.fn(),
      pasteIntoActiveTextInput: () => false, updateStatus: vi.fn(), setReplaceTextOnNextType: vi.fn(),
    });

    const key = (type: 'keydown' | 'keyup', code: string, options: KeyboardEventInit = {}) =>
      document.activeElement!.dispatchEvent(new KeyboardEvent(type, {
        bubbles: true, cancelable: true, code, altKey: true, ...options,
      }));

    try {
      input.focus();
      expect(key('keydown', 'Digit1')).toBe(true);
      expect(document.activeElement).toBe(input);
      expect(key('keydown', 'KeyS')).toBe(false);
      expect(document.activeElement).toBe(dom.settingsButton);
      key('keyup', 'KeyS');

      state.running = true;
      expect(key('keydown', 'Digit1')).toBe(false);
      expect(document.activeElement).toBe(dom.canvas);
      expect(key('keydown', 'Digit1', { altKey: false, repeat: true })).toBe(false);
      key('keyup', 'Digit1', { altKey: false });
      expect(key('keydown', 'KeyS')).toBe(false);
      expect(document.activeElement).toBe(dom.settingsButton);
      key('keyup', 'KeyS', { altKey: false });

      for (const modal of [dom.settingsModal, dom.mobileCommandDialog]) {
        dom.settingsModal.classList.toggle('hidden', modal !== dom.settingsModal);
        dom.mobileCommandDialog.open = modal === dom.mobileCommandDialog;
        const close = modal.querySelector('button')!;
        close.focus();
        expect(key('keydown', 'Digit1')).toBe(true);
        expect(key('keydown', 'KeyS')).toBe(true);
        expect(document.activeElement).toBe(close);
      }
      dom.mobileCommandDialog.open = false;

      input.focus();
      for (const options of [{ ctrlKey: true }, { metaKey: true }, { shiftKey: true }, { modifierAltGraph: true }, { isComposing: true }]) {
        expect(key('keydown', 'Digit1', options)).toBe(true);
        expect(key('keydown', 'KeyS', options)).toBe(true);
        expect(document.activeElement).toBe(input);
      }
      expect(handleModeInput).not.toHaveBeenCalled();
      expect(onModeKeyUp).not.toHaveBeenCalled();
      expect(openSettings).not.toHaveBeenCalled();
    } finally {
      for (const [type, listener, options] of listeners.mock.calls) {
        document.removeEventListener(type, listener, options);
      }
      for (const [type, listener, options] of windowListeners.mock.calls) {
        window.removeEventListener(type, listener, options);
      }
    }
  });
});

describe('keyboard context menu requests', () => {
  it.each([
    ['ContextMenu', false],
    ['F10', true],
  ])('handles %s while preserving the next pointer gesture', (code, shiftKey) => {
    const dom = setUpKeyboardDom();
    const { canvas } = dom;
    canvas.focus();
    const state = Object.assign(new InterfaceState(), { running: true });
    const openCommandPalette = vi.fn(() => { state.mode = 'commandPalette'; });
    const onPointerContextMenu = vi.fn();
    const listeners = vi.spyOn(document, 'addEventListener');
    const windowListeners = vi.spyOn(window, 'addEventListener');
    setupKeyboardInputHandlers({
      dom,
      ui: state, isRunning: () => state.running, openCommandPalette, onPointerContextMenu,
      handleModeInput: vi.fn(), getTextEntry: () => null,
      closeSettings: vi.fn(), hasBlockedArrowTeleport: () => false,
      canOpenCommandPaletteInMode: (mode) => mode === 'normal' || mode === 'commandPalette',
      getModeKeyUpTarget: () => null, onModeKeyUp: vi.fn(), onReleaseAllKeys: vi.fn(),
      pasteIntoActiveTextInput: () => false, updateStatus: vi.fn(), setReplaceTextOnNextType: vi.fn(),
    });
    const shortcut = () => canvas.dispatchEvent(new KeyboardEvent('keydown', { code, shiftKey, bubbles: true, cancelable: true }));
    const contextMenu = () => canvas.dispatchEvent(new MouseEvent('contextmenu', { bubbles: true, cancelable: true, button: 2 }));
    try {
      expect(shortcut()).toBe(false);
      expect(openCommandPalette).toHaveBeenCalledOnce();
      expect(contextMenu()).toBe(false);
      expect(onPointerContextMenu).not.toHaveBeenCalled();

      expect(shortcut()).toBe(false);
      canvas.dispatchEvent(new MouseEvent('pointerdown', { bubbles: true, button: 2 }));
      expect(contextMenu()).toBe(true);
      expect(onPointerContextMenu).toHaveBeenCalledOnce();
    } finally {
      for (const [type, listener, options] of listeners.mock.calls) {
        document.removeEventListener(type, listener, options);
      }
      for (const [type, listener, options] of windowListeners.mock.calls) {
        window.removeEventListener(type, listener, options);
      }
    }
  });
});

describe('audio shortcut key repeat', () => {
  it('toggles once per press while preserving arrows and numeric text repeat', () => {
    const dom = setUpKeyboardDom();
    const { canvas } = dom;
    canvas.focus();
    const state = Object.assign(new InterfaceState(), { running: true });
    const handleModeInput = vi.fn();
    const listeners = vi.spyOn(document, 'addEventListener');
    const windowListeners = vi.spyOn(window, 'addEventListener');
    setupKeyboardInputHandlers({
      dom,
      ui: state, isRunning: () => state.running, handleModeInput,
      getTextEntry: () => state.mode === 'chat' ? {} : null,
      closeSettings: vi.fn(), hasBlockedArrowTeleport: () => false,
      canOpenCommandPaletteInMode: () => false, openCommandPalette: vi.fn(),
      onPointerContextMenu: vi.fn(),
      getModeKeyUpTarget: () => null, onModeKeyUp: vi.fn(), onReleaseAllKeys: vi.fn(),
      pasteIntoActiveTextInput: () => false, updateStatus: vi.fn(), setReplaceTextOnNextType: vi.fn(),
    });
    const key = (type: string, code: string, shiftKey = false, repeat = false) => {
      document.dispatchEvent(new KeyboardEvent(type, { code, key: code === 'Digit4' ? '$' : code, shiftKey, repeat }));
    };
    try {
      for (const code of ['Digit1', 'Digit2', 'Digit3', 'Digit4', 'Digit5']) {
        const shiftKey = code !== 'Digit5';
        handleModeInput.mockClear();
        key('keydown', code, shiftKey);
        key('keydown', code, shiftKey, true);
        key('keydown', code, shiftKey);
        expect(handleModeInput).toHaveBeenCalledTimes(1);
        key('keyup', code, shiftKey);
        key('keydown', code, shiftKey);
        expect(handleModeInput).toHaveBeenCalledTimes(2);
        key('keyup', code, shiftKey);
      }
      handleModeInput.mockClear();
      key('keydown', 'ArrowUp');
      key('keydown', 'ArrowUp', false, true);
      expect(handleModeInput).toHaveBeenCalledTimes(2);
      key('keyup', 'ArrowUp');
      handleModeInput.mockClear();
      key('keydown', 'Quote');
      state.mode = 'chat';
      key('keydown', 'Quote', false, true);
      expect(handleModeInput).toHaveBeenCalledTimes(1);
      key('keyup', 'Quote');
      key('keydown', 'Quote');
      expect(handleModeInput).toHaveBeenCalledTimes(2);
      key('keyup', 'Quote');
      handleModeInput.mockClear();
      state.mode = 'chat';
      key('keydown', 'Digit5');
      key('keydown', 'Digit5', false, true);
      expect(handleModeInput).toHaveBeenCalledTimes(2);
      handleModeInput.mockClear();
      key('keydown', 'Enter');
      state.mode = 'normal';
      key('keydown', 'Enter', false, true);
      key('keydown', 'Enter');
      expect(handleModeInput).toHaveBeenCalledTimes(1);
      key('keyup', 'Enter');
      key('keydown', 'Enter');
      expect(handleModeInput).toHaveBeenCalledTimes(2);
    } finally {
      for (const [type, listener, options] of listeners.mock.calls) {
        document.removeEventListener(type, listener, options);
      }
      for (const [type, listener, options] of windowListeners.mock.calls) {
        window.removeEventListener(type, listener, options);
      }
    }
  });
});

describe('held keys after focus loss', () => {
  it('releases held keys when the window blurs or the tab is hidden', () => {
    const dom = setUpKeyboardDom();
    const { canvas } = dom;
    canvas.focus();
    const state = Object.assign(new InterfaceState(), { running: true });
    const onReleaseAllKeys = vi.fn();
    const handleModeInput = vi.fn();
    const listeners = vi.spyOn(document, 'addEventListener');
    const windowListeners = vi.spyOn(window, 'addEventListener');
    setupKeyboardInputHandlers({
      dom,
      ui: state, isRunning: () => state.running, handleModeInput,
      getTextEntry: () => null,
      closeSettings: vi.fn(), hasBlockedArrowTeleport: () => false,
      canOpenCommandPaletteInMode: () => false, openCommandPalette: vi.fn(),
      onPointerContextMenu: vi.fn(),
      getModeKeyUpTarget: () => null, onModeKeyUp: vi.fn(), onReleaseAllKeys,
      pasteIntoActiveTextInput: () => false, updateStatus: vi.fn(), setReplaceTextOnNextType: vi.fn(),
    });
    const hidden = vi.spyOn(document, 'hidden', 'get');
    try {
      document.dispatchEvent(new KeyboardEvent('keydown', { code: 'ArrowUp', key: 'ArrowUp' }));
      expect(state.keysPressed.ArrowUp).toBe(true);
      window.dispatchEvent(new Event('blur'));
      expect(state.keysPressed.ArrowUp).toBe(false);
      expect(onReleaseAllKeys).toHaveBeenCalledTimes(1);

      document.dispatchEvent(new KeyboardEvent('keydown', { code: 'ArrowUp', key: 'ArrowUp' }));
      hidden.mockReturnValue(false);
      document.dispatchEvent(new Event('visibilitychange'));
      expect(state.keysPressed.ArrowUp).toBe(true);
      hidden.mockReturnValue(true);
      document.dispatchEvent(new Event('visibilitychange'));
      expect(state.keysPressed.ArrowUp).toBe(false);
      expect(onReleaseAllKeys).toHaveBeenCalledTimes(2);

      for (const code of ['KeyW', 'KeyA', 'KeyS', 'KeyD']) {
        document.dispatchEvent(new KeyboardEvent('keydown', { code, key: code.slice(-1).toLowerCase() }));
        expect(state.keysPressed[code]).toBe(true);
        document.dispatchEvent(new KeyboardEvent('keyup', { code }));
        expect(state.keysPressed[code]).toBe(false);
        document.dispatchEvent(new KeyboardEvent('keydown', { code, shiftKey: true }));
        expect(state.keysPressed[code]).toBe(false);
        document.dispatchEvent(new KeyboardEvent('keyup', { code }));
      }
      state.mode = 'chat';
      document.dispatchEvent(new KeyboardEvent('keydown', { code: 'KeyD', key: 'd' }));
      expect(state.keysPressed.KeyD).toBe(false);
      state.mode = 'normal';
      document.dispatchEvent(new KeyboardEvent('keydown', { code: 'KeyD', key: 'd', repeat: true }));
      expect(state.keysPressed.KeyD).toBe(false);
      document.dispatchEvent(new KeyboardEvent('keyup', { code: 'KeyD' }));
      document.dispatchEvent(new KeyboardEvent('keydown', { code: 'KeyD', key: 'd' }));
      expect(state.keysPressed.KeyD).toBe(true);
      window.dispatchEvent(new Event('blur'));
      expect(state.keysPressed.KeyD).toBe(false);

      // A page key held in a menu keeps repeating there and does not climb once the menu closes.
      state.mode = 'listItems';
      handleModeInput.mockClear();
      document.dispatchEvent(new KeyboardEvent('keydown', { code: 'PageDown', key: 'PageDown' }));
      document.dispatchEvent(new KeyboardEvent('keydown', { code: 'PageDown', key: 'PageDown', repeat: true }));
      expect(handleModeInput).toHaveBeenCalledTimes(2);
      expect(state.keysPressed.PageDown).toBe(false);
      state.mode = 'normal';
      document.dispatchEvent(new KeyboardEvent('keydown', { code: 'PageDown', key: 'PageDown', repeat: true }));
      expect(state.keysPressed.PageDown).toBe(false);
      // Some environments repeat without the repeat flag; the key is still down, so it stays disarmed.
      document.dispatchEvent(new KeyboardEvent('keydown', { code: 'PageDown', key: 'PageDown' }));
      expect(state.keysPressed.PageDown).toBe(false);
      document.dispatchEvent(new KeyboardEvent('keyup', { code: 'PageDown' }));
      document.dispatchEvent(new KeyboardEvent('keydown', { code: 'PageDown', key: 'PageDown' }));
      document.dispatchEvent(new KeyboardEvent('keydown', { code: 'PageDown', key: 'PageDown', repeat: true }));
      expect(state.keysPressed.PageDown).toBe(true);
      document.dispatchEvent(new KeyboardEvent('keyup', { code: 'PageDown' }));
      expect(state.keysPressed.PageDown).toBe(false);

      // A page key that itself closes a stale menu does not climb either.
      state.mode = 'listItems';
      handleModeInput.mockImplementationOnce(() => { state.mode = 'normal'; });
      document.dispatchEvent(new KeyboardEvent('keydown', { code: 'PageUp', key: 'PageUp' }));
      expect(state.mode).toBe('normal');
      expect(state.keysPressed.PageUp).toBe(false);
      document.dispatchEvent(new KeyboardEvent('keyup', { code: 'PageUp' }));
    } finally {
      for (const [type, listener, options] of listeners.mock.calls) {
        document.removeEventListener(type, listener, options);
      }
      for (const [type, listener, options] of windowListeners.mock.calls) {
        window.removeEventListener(type, listener, options);
      }
    }
  });
});

describe('command menu keys in a text field', () => {
  it('types Shift+K but opens commands from the context menu key', () => {
    const dom = setUpKeyboardDom();
    const state = Object.assign(new InterfaceState(), { running: true });
    state.mode = 'itemInteractionText';
    const handleModeInput = vi.fn();
    const openCommandPalette = vi.fn();
    setupKeyboardInputHandlers({
      dom, ui: state, isRunning: () => true, handleModeInput, onModeKeyUp: vi.fn(),
      getTextEntry: () => ({}),
      closeSettings: vi.fn(), hasBlockedArrowTeleport: () => false,
      canOpenCommandPaletteInMode: () => true, openCommandPalette,
      onPointerContextMenu: vi.fn(), getModeKeyUpTarget: () => null, onReleaseAllKeys: vi.fn(),
      pasteIntoActiveTextInput: () => false, updateStatus: vi.fn(), setReplaceTextOnNextType: vi.fn(),
    });
    dom.canvas.focus();
    const press = (code: string, key: string, shiftKey = false) => {
      dom.canvas.dispatchEvent(new KeyboardEvent('keydown', { bubbles: true, cancelable: true, code, key, shiftKey }));
      dom.canvas.dispatchEvent(new KeyboardEvent('keyup', { bubbles: true, cancelable: true, code, key, shiftKey }));
    };
    press('KeyK', 'K', true);
    expect(openCommandPalette).not.toHaveBeenCalled();
    expect(handleModeInput).toHaveBeenCalledWith(expect.objectContaining({ code: 'KeyK', key: 'K' }));
    press('ContextMenu', 'ContextMenu');
    expect(openCommandPalette).toHaveBeenCalledTimes(1);
  });
});

describe('ordered list moves', () => {
  it('forwards Alt+Up and Alt+Down outside the grid but keeps other Alt keys and normal mode for the browser', () => {
    const dom = setUpKeyboardDom();
    const state = Object.assign(new InterfaceState(), { running: true });
    const handleModeInput = vi.fn();
    setupKeyboardInputHandlers({
      dom, ui: state, isRunning: () => state.running, handleModeInput, onModeKeyUp: vi.fn(),
      getTextEntry: () => null,
      closeSettings: vi.fn(), hasBlockedArrowTeleport: () => false,
      canOpenCommandPaletteInMode: () => false, openCommandPalette: vi.fn(),
      onPointerContextMenu: vi.fn(), getModeKeyUpTarget: () => 'pianoUse', onReleaseAllKeys: vi.fn(),
      pasteIntoActiveTextInput: () => false, updateStatus: vi.fn(), setReplaceTextOnNextType: vi.fn(),
    });
    dom.canvas.focus();
    const press = (code: string) => {
      dom.canvas.dispatchEvent(new KeyboardEvent('keydown', { bubbles: true, cancelable: true, code, altKey: true }));
      dom.canvas.dispatchEvent(new KeyboardEvent('keyup', { bubbles: true, cancelable: true, code, altKey: true }));
    };
    state.mode = 'normal';
    press('ArrowUp');
    state.mode = 'itemInteraction';
    press('ArrowLeft');
    expect(handleModeInput).not.toHaveBeenCalled();
    press('ArrowDown');
    expect(handleModeInput).toHaveBeenCalledExactlyOnceWith(expect.objectContaining({ code: 'ArrowDown', altKey: true }));
  });
});
