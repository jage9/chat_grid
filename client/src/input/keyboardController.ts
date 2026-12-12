import { copyToClipboard } from './clipboardCopy';
import type { MobileTextEntry } from './mobileController';
import type { GameMode, InterfaceState } from '../state/interfaceState';
import { CLIMBING_KEYS, WALKING_LETTERS } from './movement';
import { isContextMenuShortcut, opensActionMenu, type ModeInput } from './commandTypes';
import { setupGridContextMenu } from './contextMenuController';

type KeyboardControllerDeps = {
  dom: {
    settingsModal: HTMLDivElement;
    settingsButton: HTMLButtonElement;
    mobileCommandDialog: HTMLDialogElement;
    canvas: HTMLCanvasElement;
  };
  ui: InterfaceState;
  isRunning: () => boolean;
  getTextEntry: () => Pick<MobileTextEntry, 'secret' | 'readOnly'> | null;
  closeSettings: () => void;
  hasBlockedArrowTeleport: (code: string, shiftKey: boolean) => boolean;
  handleModeInput: (input: ModeInput) => void;
  handleGlobalInput?: (input: ModeInput) => boolean;
  canOpenCommandPaletteInMode: (mode: GameMode) => boolean;
  openCommandPalette: () => void;
  onPointerContextMenu: (event: MouseEvent) => void;
  getModeKeyUpTarget: (activeMode: GameMode) => GameMode | null;
  onModeKeyUp: (mode: GameMode, input: Pick<ModeInput, 'code' | 'shiftKey'>) => void;
  onReleaseAllKeys: () => void;
  onClimbKeyDown?: (direction: 'up' | 'down') => void;
  pasteIntoActiveTextInput: (text: string) => boolean;
  updateStatus: (message: string) => void;
  setReplaceTextOnNextType: (value: boolean) => void;
};

/**
 * Wires global keyboard/paste input handlers and leaves mode-specific behavior to injected callbacks.
 */
export function setupKeyboardInputHandlers(deps: KeyboardControllerDeps): void {
  let internalClipboardText = '';
  const keysDown = new Set<string>();
  const focusShortcutKeysDown = new Set<string>();
  const globalShortcutKeysDown = new Set<string>();
  const armContextMenuGuard = setupGridContextMenu(
    deps.dom.canvas,
    () => deps.isRunning() && deps.canOpenCommandPaletteInMode(deps.ui.mode),
    deps.onPointerContextMenu,
  );

  async function copyText(): Promise<void> {
    const { mode, nicknameInput } = deps.ui;
    internalClipboardText = nicknameInput;
    const message = await copyToClipboard(nicknameInput);
    if (deps.ui.mode === mode && deps.ui.nicknameInput === nicknameInput) deps.updateStatus(message);
  }

  function isTypingKey(code: string): boolean {
    return code.startsWith('Key') || code === 'Space' || code === 'Quote';
  }

  function codeFromKey(key: string, location: number): string | null {
    if (key === 'ContextMenu' || key === 'Apps' || key === 'F10') return key === 'Apps' ? 'ContextMenu' : key;
    if (key === 'Escape' || key === 'Esc') return 'Escape';
    if (key === 'Enter' || key === 'Return') return 'Enter';
    if (key === 'Backspace') return 'Backspace';
    if (key === 'Delete' || key === 'Del') return 'Delete';
    if (key === 'ArrowUp' || key === 'Up') return 'ArrowUp';
    if (key === 'ArrowDown' || key === 'Down') return 'ArrowDown';
    if (key === 'ArrowLeft' || key === 'Left') return 'ArrowLeft';
    if (key === 'ArrowRight' || key === 'Right') return 'ArrowRight';
    if (key === 'Home') return 'Home';
    if (key === 'End') return 'End';
    if (key === 'PageUp') return 'PageUp';
    if (key === 'PageDown') return 'PageDown';
    if (key === 'Tab') return 'Tab';
    if (key === ' ' || key === 'Spacebar') return 'Space';
    if (key.length === 1) {
      if (/^[a-z]$/i.test(key)) return `Key${key.toUpperCase()}`;
      if (/^[0-9]$/.test(key)) return `Digit${key}`;
      if (key === '!') return 'Digit1';
      if (key === '@') return 'Digit2';
      if (key === '#') return 'Digit3';
      if (key === '$') return 'Digit4';
      if (key === '%') return 'Digit5';
      if (key === '^') return 'Digit6';
      if (key === '&') return 'Digit7';
      if (key === '*') return 'Digit8';
      if (key === '(') return 'Digit9';
      if (key === ')') return 'Digit0';
      if (key === '+' && location === 3) return 'NumpadAdd';
      if (key === '-' && location === 3) return 'NumpadSubtract';
      if (key === '+' || key === '=') return 'Equal';
      if (key === '-' || key === '_') return 'Minus';
      if (key === '/' || key === '?') return 'Slash';
      if (key === ',' || key === '<') return 'Comma';
      if (key === '.' || key === '>') return 'Period';
      if (key === ';' || key === ':') return 'Semicolon';
      if (key === "'" || key === '"') return 'Quote';
      if (key === '[' || key === '{') return 'BracketLeft';
      if (key === ']' || key === '}') return 'BracketRight';
      if (key === '\\' || key === '|') return 'Backslash';
    }
    return null;
  }

  function normalizeInputCode(event: KeyboardEvent): string {
    if (event.code && event.code !== 'Unidentified') {
      return event.code;
    }
    return codeFromKey(event.key, event.location) ?? event.code ?? '';
  }

  document.addEventListener('keydown', (event) => {
    const code = normalizeInputCode(event);
    if (!code) return;
    const hasShortcutModifier = event.ctrlKey || event.metaKey;
    const settingsOpen = !deps.dom.settingsModal.classList.contains('hidden');

    if (focusShortcutKeysDown.has(code)) {
      event.preventDefault();
      return;
    }

    if (event.altKey && !hasShortcutModifier && !event.shiftKey && !event.getModifierState('AltGraph')
      && !event.isComposing && !event.defaultPrevented && !settingsOpen && !deps.dom.mobileCommandDialog.open) {
      const target = code === 'KeyS' ? deps.dom.settingsButton
        : code === 'Digit1' && deps.isRunning() ? deps.dom.canvas : null;
      if (target) {
        event.preventDefault();
        if (!event.repeat) {
          focusShortcutKeysDown.add(code);
          target.focus();
        }
        return;
      }
    }

    const input: ModeInput = {
      code,
      key: event.key,
      ctrlKey: hasShortcutModifier,
      shiftKey: event.shiftKey,
      repeat: event.repeat,
      altKey: event.altKey,
    };

    if (settingsOpen && code === 'Escape') {
      event.preventDefault();
      if (!event.repeat) deps.closeSettings();
      return;
    }

    if (!deps.isRunning()) return;
    if (document.activeElement !== deps.dom.canvas) return;
    if (event.defaultPrevented || event.isComposing) return;
    if (settingsOpen || deps.dom.mobileCommandDialog.open) return;
    const textEntry = deps.getTextEntry();
    if (event.getModifierState('AltGraph') && !textEntry) return;
    if (!textEntry && !hasShortcutModifier && !event.altKey
      && deps.handleGlobalInput?.(input)) {
      event.preventDefault();
      globalShortcutKeysDown.add(code);
      return;
    }
    // Alt is left to the browser except Alt+Up and Alt+Down, which move a list entry.
    if (event.altKey && (deps.ui.mode === 'normal' || (code !== 'ArrowUp' && code !== 'ArrowDown'))) return;
    if (hasShortcutModifier && (!textEntry || textEntry.secret)) return;
    if (deps.hasBlockedArrowTeleport(code, event.shiftKey)) {
      event.preventDefault();
      return;
    }

    const isNativePasteShortcut = hasShortcutModifier && textEntry && code === 'KeyV';
    if ((deps.ui.mode !== 'normal' || !code.startsWith('Arrow')) && !isNativePasteShortcut) {
      event.preventDefault();
    }

    if (hasShortcutModifier && textEntry) {
      if (code === 'KeyV') {
        return;
      }
      if (code === 'KeyC') {
        void copyText();
        return;
      }
      if (code === 'KeyX') {
        if (textEntry.readOnly) return;
        const text = deps.ui.nicknameInput;
        internalClipboardText = text;
        void navigator.clipboard?.writeText(text).catch(() => undefined);
        deps.ui.setDraft('');
        deps.setReplaceTextOnNextType(false);
        deps.updateStatus('cut');
        return;
      }
    }

    const isAudioToggle = deps.ui.mode === 'normal' && /^Digit[1-5]$/.test(code);
    const isActivation = code === 'Enter' || code === 'Escape';
    if (isActivation && (event.repeat || keysDown.has(code))) return;
    if (isAudioToggle && event.repeat) return;
    if ((isTypingKey(code) || isAudioToggle) && keysDown.has(code)) return;
    const freshPress = !event.repeat && !keysDown.has(code);
    keysDown.add(code);

    // In a text field Shift+K types a letter; only the context menu keys open commands there.
    const opensCommandPalette =
      deps.canOpenCommandPaletteInMode(deps.ui.mode) &&
      (textEntry ? isContextMenuShortcut(code, event.shiftKey) : opensActionMenu(code, event.shiftKey));
    if (opensCommandPalette) {
      if (isContextMenuShortcut(code, event.shiftKey)) armContextMenuGuard();
      deps.openCommandPalette();
      deps.ui.setKeyPressed(code, true);
      return;
    }

    const walkingAlias = WALKING_LETTERS.has(code);
    const startedInNormal = deps.ui.mode === 'normal';
    const canWalk = startedInNormal && !event.shiftKey && !hasShortcutModifier;
    deps.handleModeInput(input);
    if (CLIMBING_KEYS.has(code)) {
      // Page keys climb only from a fresh press in normal mode. A page jump held in a menu,
      // or one that closes the menu, stays in the menu.
      if (freshPress) {
        deps.ui.setKeyPressed(code, canWalk && deps.ui.mode === 'normal');
        if (deps.ui.keysPressed[code]) deps.onClimbKeyDown?.(code === 'PageUp' ? 'up' : 'down');
      }
      return;
    }
    deps.ui.setKeyPressed(code, !walkingAlias || (canWalk && deps.ui.mode === 'normal'));
  });

  document.addEventListener('keyup', (event) => {
    const code = normalizeInputCode(event);
    if (focusShortcutKeysDown.delete(code)) return;
    if (globalShortcutKeysDown.delete(code)) return;
    keysDown.delete(code);
    const keyUpMode = deps.getModeKeyUpTarget(deps.ui.mode);
    if (code && keyUpMode) {
      deps.onModeKeyUp(keyUpMode, {
        code,
        shiftKey: event.shiftKey,
      });
    }
    if (code) {
      deps.ui.setKeyPressed(code, false);
    }
    if (event.code && event.code !== code) {
      deps.ui.setKeyPressed(event.code, false);
    }
  });

  function releaseGridKeys(): void {
    keysDown.clear();
    globalShortcutKeysDown.clear();
    deps.ui.releaseKeys();
    deps.onReleaseAllKeys();
  }

  function releaseAllKeys(): void {
    focusShortcutKeysDown.clear();
    releaseGridKeys();
  }

  window.addEventListener('blur', releaseAllKeys);
  deps.dom.canvas.addEventListener('blur', releaseGridKeys);
  document.addEventListener('visibilitychange', () => {
    if (document.hidden) releaseAllKeys();
  });

  document.addEventListener('paste', (event) => {
    if (document.activeElement !== deps.dom.canvas) return;
    if (!deps.isRunning()) return;
    const pasted = event.clipboardData?.getData('text') ?? internalClipboardText;
    if (!deps.pasteIntoActiveTextInput(pasted)) return;
    event.preventDefault();
    deps.updateStatus('pasted');
  });
}
