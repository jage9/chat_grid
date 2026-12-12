import type { TextInsert } from './textInserts';
import { isContextMenuShortcut, opensActionMenu, type ModeInput } from './commandTypes';
import { createKeyboardContextMenuGuard, isKeyboardContextMenu } from './contextMenuController';
import type { GameMode } from '../state/interfaceState';

type DirectionCode = 'ArrowUp' | 'ArrowDown' | 'ArrowLeft' | 'ArrowRight';

export type MobileTextEntry = {
  label: string;
  value: string;
  maxLength: number;
  inputMode: 'text' | 'decimal' | 'numeric' | 'url';
  secret?: boolean;
  readOnly?: boolean;
  submitLabel: string;
  /** Offered from the field's command menu and inserted at the cursor. */
  inserts?: readonly TextInsert[];
};

export type MobileCommand = {
  id: string;
  label: string;
  section: string;
  tooltip: string;
  run: () => void | Promise<void>;
};

type MobileControllerDeps = {
  dom: {
    container: HTMLElement;
    body: HTMLElement;
    toggle: HTMLButtonElement;
    enabled: HTMLInputElement;
    up: HTMLButtonElement;
    down: HTMLButtonElement;
    left: HTMLButtonElement;
    right: HTMLButtonElement;
    use: HTMLButtonElement;
    back: HTMLButtonElement;
    chat: HTMLButtonElement;
    commands: HTMLButtonElement;
    mute: HTMLButtonElement;
    /** Optional contextual entry point shown for the selected user row. */
    selectedUserRow?: HTMLButtonElement;
    commandDialog: HTMLDialogElement;
    commandTitle?: HTMLElement;
    commandList: HTMLElement;
    commandClose: HTMLButtonElement;
    textForm: HTMLFormElement;
    textLabel: HTMLLabelElement;
    textInput: HTMLInputElement;
    textSubmit: HTMLButtonElement;
    textCancel: HTMLButtonElement;
  };
  getRunning: () => boolean;
  getMode: () => GameMode;
  getMuted: () => boolean;
  getCommands: () => MobileCommand[];
  getCommandContext?: () => string;
  isCommandAvailable?: (id: string) => boolean;
  /** Fetches current server-owned menu rows before opening touch commands. */
  requestCommands?: (apply: (commands: MobileCommand[]) => void) => void;
  canRequestCommands?: (mode: GameMode) => boolean;
  getSelectedUserLabel?: () => string | null;
  dispatchInput: (input: ModeInput) => void;
  pressDirection: (code: DirectionCode) => void;
  releaseDirection: (code: DirectionCode) => void;
  openChat: () => void;
  focusGrid: () => void;
  toggleMute: () => void;
  getTextEntry: () => MobileTextEntry | null;
  canFocusTextEntry?: () => boolean;
  setTextEntry: (value: string, cursor: number) => void;
  loadEnabled: () => boolean | null;
  saveEnabled: (value: boolean) => void;
  loadExpanded: () => boolean;
  saveExpanded: (value: boolean) => void;
};

export type MobileController = {
  sync: () => void;
  releaseAllDirections: () => void;
};

const inputFor = (code: string, key = code): ModeInput => ({
  code,
  key,
  ctrlKey: false,
  shiftKey: false,
});

/** Wires the accessible touch dock to the same mode actions used by keyboard input. */
export function setupMobileControls(deps: MobileControllerDeps): MobileController {
  const coarsePointer = window.matchMedia('(hover: none), (pointer: coarse)').matches;
  let enabled = deps.loadEnabled() ?? coarsePointer;
  let expanded = deps.loadExpanded();
  let renderedTextLabel = '';
  let renderedTextMode: GameMode | null = null;
  let renderedSnapshot = '';
  let textFocusGeneration = 0;
  let commandReturnFocus: HTMLElement = deps.dom.commands;
  let commandOpenedFromSelectedUser = false;
  let commandRequest = 0;
  let commandContext: string | null = null;
  const activeDirections = new Map<number, DirectionCode>();

  const directionButtons: Array<[HTMLButtonElement, DirectionCode]> = [
    [deps.dom.up, 'ArrowUp'],
    [deps.dom.down, 'ArrowDown'],
    [deps.dom.left, 'ArrowLeft'],
    [deps.dom.right, 'ArrowRight'],
  ];

  function releaseDirection(pointerId: number): void {
    const code = activeDirections.get(pointerId);
    if (!code) return;
    activeDirections.delete(pointerId);
    deps.releaseDirection(code);
  }

  function releaseAllDirections(): void {
    for (const code of activeDirections.values()) {
      deps.releaseDirection(code);
    }
    activeDirections.clear();
  }

  function closeCommandDialog(): void {
    commandRequest += 1;
    commandContext = null;
    if (deps.dom.commandDialog.open) deps.dom.commandDialog.close();
    if (deps.dom.commandTitle) deps.dom.commandTitle.textContent = 'Commands';
    commandOpenedFromSelectedUser = false;
  }

  function currentCommandContext(): string {
    return deps.getCommandContext?.() ?? `${deps.getMode()}:${deps.getSelectedUserLabel?.() ?? ''}`;
  }

  function restoreCommandFocus(): void {
    if (commandReturnFocus.isConnected && !commandReturnFocus.hidden) commandReturnFocus.focus();
    if (document.activeElement !== commandReturnFocus && deps.getRunning()) deps.focusGrid();
  }

  function openCommandDialog(commands: MobileCommand[], title: string, returnFocus: HTMLElement): void {
    if (commands.length === 0 || deps.dom.commandDialog.open) return;
    const owner = commandRequest;
    deps.dom.commandList.replaceChildren();
    const sections = new Map<string, MobileCommand[]>();
    for (const command of commands) {
      const sectionCommands = sections.get(command.section) ?? [];
      sectionCommands.push(command);
      sections.set(command.section, sectionCommands);
    }
    for (const [section, sectionCommands] of sections) {
      if (section !== title) {
        const heading = document.createElement('h3');
        heading.textContent = section;
        deps.dom.commandList.appendChild(heading);
      }
      for (const command of sectionCommands) {
        const button = document.createElement('button');
        button.type = 'button';
        button.textContent = command.label;
        button.title = command.tooltip;
        button.dataset['commandId'] = command.id;
        button.addEventListener('click', () => {
          if (owner !== commandRequest || !deps.dom.commandDialog.open) return;
          const current = deps.getRunning() && commandContext === currentCommandContext();
          const allowed = current && (deps.isCommandAvailable?.(command.id) ?? true);
          closeCommandDialog();
          if (!allowed) { restoreCommandFocus(); return; }
          void command.run();
          sync();
          if (deps.getTextEntry()) {
            if (!enabled) deps.focusGrid();
          } else if (current && document.activeElement === document.body) restoreCommandFocus();
        });
        deps.dom.commandList.appendChild(button);
      }
    }
    if (deps.dom.commandTitle) deps.dom.commandTitle.textContent = title;
    deps.dom.commandDialog.showModal();
    deps.dom.commandList.querySelector<HTMLButtonElement>('button')?.focus();
    commandReturnFocus = returnFocus;
    commandOpenedFromSelectedUser = returnFocus === deps.dom.selectedUserRow;
  }

  function requestCommandDialog(title: string, returnFocus: HTMLElement): void {
    if (deps.dom.commandDialog.open) return;
    returnFocus.focus();
    const context = currentCommandContext();
    const request = ++commandRequest;
    commandContext = context;
    const open = (commands: MobileCommand[]) => {
      if (request !== commandRequest) return;
      if (!deps.getRunning() || currentCommandContext() !== context
        || commandContext !== context || document.activeElement !== returnFocus || !commands.length) {
        commandContext = null;
        return;
      }
      openCommandDialog(commands, title, returnFocus);
    };
    if (deps.requestCommands) deps.requestCommands(open);
    else open(deps.getCommands());
  }

  function syncTextEntry(config: MobileTextEntry | null): boolean {
    if (!config && deps.getRunning() && enabled && deps.dom.textForm.contains(document.activeElement)) {
      deps.focusGrid();
    }
    deps.dom.textForm.classList.toggle('hidden', config === null);
    if (!config) {
      textFocusGeneration += 1;
      renderedTextMode = null;
      renderedTextLabel = '';
      deps.dom.textInput.value = '';
      deps.dom.textInput.type = 'text';
      return false;
    }

    const mode = deps.getMode();
    deps.dom.textLabel.textContent = config.label;
    deps.dom.textInput.readOnly = !!config.readOnly;
    deps.dom.textInput.type = config.secret ? 'password' : 'text';
    deps.dom.textInput.autocomplete = config.secret ? 'off' : 'on';
    deps.dom.textInput.maxLength = config.maxLength * 2;
    deps.dom.textInput.inputMode = config.inputMode;
    deps.dom.textInput.enterKeyHint = config.submitLabel === 'Send' ? 'send' : 'done';
    deps.dom.textSubmit.textContent = config.submitLabel;
    if (renderedTextMode !== mode || renderedTextLabel !== config.label) {
      renderedTextMode = mode;
      renderedTextLabel = config.label;
      deps.dom.textInput.value = config.value;
      const owner = ++textFocusGeneration;
      requestAnimationFrame(() => {
        if (owner !== textFocusGeneration || !deps.getRunning() || !enabled || deps.getMode() !== mode
          || deps.canFocusTextEntry?.() === false) return;
        const current = deps.getTextEntry();
        if (!current || current.label !== config.label) return;
        deps.dom.textInput.focus({ preventScroll: true });
        deps.dom.textInput.setSelectionRange(current.value.length, current.value.length);
      });
    } else if (document.activeElement !== deps.dom.textInput && deps.dom.textInput.value !== config.value) {
      deps.dom.textInput.value = config.value;
    }
    return true;
  }

  function sync(): void {
    const running = deps.getRunning();
    const mode = deps.getMode();
    const muted = deps.getMuted();
    const textEntry = deps.getTextEntry();
    const selectedUserLabel = deps.getSelectedUserLabel?.() ?? null;
    const snapshot = JSON.stringify({
      running,
      enabled,
      expanded,
      mode,
      muted,
      textEntry,
      selectedUserLabel,
    });
    if (commandContext !== null && (!running || commandContext !== currentCommandContext())) {
      const restore = running && deps.dom.commandDialog.contains(document.activeElement) && !textEntry;
      closeCommandDialog();
      if (restore) deps.focusGrid();
    }
    if (snapshot === renderedSnapshot) return;
    renderedSnapshot = snapshot;
    deps.dom.enabled.checked = enabled;
    deps.dom.container.classList.toggle('hidden', !running || !enabled);
    deps.dom.container.dataset['expanded'] = String(expanded);
    deps.dom.body.hidden = !expanded;
    deps.dom.toggle.setAttribute('aria-expanded', String(expanded));
    deps.dom.toggle.textContent = expanded ? 'Hide controls' : 'Show controls';

    const hasSelectedUser = running && mode === 'listUsers' && Boolean(selectedUserLabel) && Boolean(deps.dom.selectedUserRow);
    if (deps.dom.selectedUserRow) {
      deps.dom.selectedUserRow.hidden = !hasSelectedUser;
      if (hasSelectedUser) {
        deps.dom.selectedUserRow.textContent = selectedUserLabel;
        deps.dom.selectedUserRow.setAttribute('aria-label', `${selectedUserLabel} actions`);
      }
    }

    if (!running) {
      releaseAllDirections();
      closeCommandDialog();
      syncTextEntry(null);
      return;
    }
    if (!enabled) {
      releaseAllDirections();
      if (!commandOpenedFromSelectedUser) closeCommandDialog();
      syncTextEntry(null);
      return;
    }

    const availableCommands = deps.getCommands();

    const editingText = syncTextEntry(textEntry);
    const inNormalMode = mode === 'normal';
    if (!inNormalMode) releaseAllDirections();
    for (const [button] of directionButtons) {
      button.disabled = editingText;
    }
    deps.dom.up.setAttribute('aria-label', 'Up');
    deps.dom.down.setAttribute('aria-label', 'Down');
    deps.dom.left.setAttribute('aria-label', 'Left');
    deps.dom.right.setAttribute('aria-label', 'Right');
    deps.dom.use.textContent = inNormalMode ? 'Use' : 'Select';
    deps.dom.use.disabled = editingText;
    deps.dom.back.disabled = inNormalMode || editingText;
    deps.dom.chat.disabled = !inNormalMode;
    deps.dom.commands.disabled = (availableCommands.length === 0 && !deps.canRequestCommands?.(mode)) || editingText;
    deps.dom.commands.textContent = mode === 'listUsers' ? 'Actions' : 'Commands';
    deps.dom.mute.textContent = muted ? 'Unmute' : 'Mute';
    deps.dom.mute.setAttribute('aria-pressed', String(muted));
  }

  deps.dom.enabled.addEventListener('change', () => {
    enabled = deps.dom.enabled.checked;
    deps.saveEnabled(enabled);
    sync();
  });

  deps.dom.toggle.addEventListener('click', () => {
    expanded = !expanded;
    deps.saveExpanded(expanded);
    sync();
  });

  for (const [button, code] of directionButtons) {
    button.addEventListener('pointerdown', (event) => {
      if (!deps.getRunning() || deps.getMode() !== 'normal' || button.disabled) return;
      event.preventDefault();
      button.setPointerCapture(event.pointerId);
      activeDirections.set(event.pointerId, code);
      deps.pressDirection(code);
    });
    button.addEventListener('pointerup', (event) => releaseDirection(event.pointerId));
    button.addEventListener('pointercancel', (event) => releaseDirection(event.pointerId));
    button.addEventListener('lostpointercapture', (event) => releaseDirection(event.pointerId));
    button.addEventListener('click', (event) => {
      if (!deps.getRunning() || button.disabled) return;
      if (deps.getMode() === 'normal') {
        if (event.detail === 0) {
          deps.pressDirection(code);
          requestAnimationFrame(() => deps.releaseDirection(code));
        }
        return;
      }
      deps.dispatchInput(inputFor(code));
      sync();
    });
  }

  deps.dom.use.addEventListener('click', () => {
    if (!deps.getRunning()) return;
    deps.dispatchInput(inputFor('Enter'));
    sync();
  });
  deps.dom.back.addEventListener('click', () => {
    if (!deps.getRunning()) return;
    deps.dispatchInput(inputFor('Escape'));
    sync();
  });
  deps.dom.chat.addEventListener('click', () => {
    if (!deps.getRunning()) return;
    deps.openChat();
    sync();
  });
  deps.dom.commands.addEventListener('click', () => {
    if (!deps.getRunning()) return;
    const mode = deps.getMode();
    requestCommandDialog(mode === 'listUsers' ? 'User actions' : 'Commands', deps.dom.commands);
  });
  const selectedUserRow = deps.dom.selectedUserRow;
  if (selectedUserRow) {
    const guard = createKeyboardContextMenuGuard(selectedUserRow, deps.dom.commandDialog);
    const openUserActions = (event: Event) => {
      if (!deps.getRunning() || deps.getMode() !== 'listUsers') return;
      event.preventDefault();
      if (!deps.dom.commandDialog.open) requestCommandDialog('User actions', selectedUserRow);
      if (event instanceof KeyboardEvent && isContextMenuShortcut(event.code || event.key, event.shiftKey)) guard.arm();
    };
    selectedUserRow.addEventListener('click', openUserActions);
    selectedUserRow.addEventListener('contextmenu', (event) => {
      if (!guard.cancelFollowUp(event)) openUserActions(event);
    });
    selectedUserRow.addEventListener('keydown', (event) => {
      if (!opensActionMenu(event.code || event.key, event.shiftKey)) return;
      openUserActions(event);
    });
    deps.dom.commandDialog.addEventListener('contextmenu', (event) => {
      if (guard.cancelFollowUp(event)) return;
      if (commandOpenedFromSelectedUser && isKeyboardContextMenu(event)) event.preventDefault();
    });
  }
  deps.dom.mute.addEventListener('click', () => {
    if (!deps.getRunning()) return;
    deps.toggleMute();
    sync();
  });

  function renderedTextEntry(): MobileTextEntry | null {
    const config = deps.getTextEntry();
    return config && deps.getMode() === renderedTextMode && config.label === renderedTextLabel ? config : null;
  }

  function commitTextValue(): void {
    const config = renderedTextEntry();
    if (!config || config.readOnly) return;
    const input = deps.dom.textInput.value;
    const value = config.value === input ? input : Array.from(input).slice(0, config.maxLength).join('');
    deps.setTextEntry(value, Math.min(value.length, deps.dom.textInput.selectionStart ?? value.length));
    const accepted = deps.getTextEntry();
    if (accepted && deps.dom.textInput.value !== accepted.value) deps.dom.textInput.value = accepted.value;
  }

  deps.dom.textInput.addEventListener('input', commitTextValue);
  deps.dom.textInput.addEventListener('select', commitTextValue);
  deps.dom.textForm.addEventListener('submit', (event) => {
    event.preventDefault();
    if (!deps.getRunning() || !renderedTextEntry()) return;
    commitTextValue();
    deps.dispatchInput(inputFor('Enter'));
    sync();
  });
  deps.dom.textCancel.addEventListener('click', () => {
    if (!deps.getRunning() || !renderedTextEntry()) return;
    deps.dispatchInput(inputFor('Escape'));
    sync();
  });
  deps.dom.commandClose.addEventListener('click', () => {
    closeCommandDialog();
    restoreCommandFocus();
  });
  deps.dom.commandDialog.addEventListener('cancel', event => {
    event.preventDefault();
    closeCommandDialog();
    restoreCommandFocus();
  });

  window.addEventListener('keydown', (event) => {
    if (event.key !== 'Escape' || commandContext === null || deps.dom.commandDialog.open) return;
    closeCommandDialog();
  }, true);

  window.addEventListener('blur', releaseAllDirections);
  document.addEventListener('visibilitychange', () => {
    if (document.hidden) releaseAllDirections();
  });

  sync();
  return { sync, releaseAllDirections };
}
