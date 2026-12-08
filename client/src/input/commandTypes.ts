import { describeCharacter } from './textInput';

export type ModeInput = {
  code: string;
  key: string;
  ctrlKey: boolean;
  shiftKey: boolean;
  repeat?: boolean;
  /** Alt+Up and Alt+Down move the selected entry of an ordered list. */
  altKey?: boolean;
};

/** Alt+Up or Alt+Down: move the selected entry of an ordered list, or null. */
export function orderedMove(input: Pick<ModeInput, 'code' | 'altKey'>): 'up' | 'down' | null {
  if (!input.altKey) return null;
  return input.code === 'ArrowUp' ? 'up' : input.code === 'ArrowDown' ? 'down' : null;
}

/** The spoken shortcut for an ordered list's move action, or '' for any other action. */
export function orderedMoveShortcut(actionId: string): string {
  if (actionId === 'up' || actionId === 'earlier') return 'Alt Up Arrow';
  if (actionId === 'down' || actionId === 'later') return 'Alt Down Arrow';
  return '';
}

export type CommandDescriptor<CommandId extends string = string> = {
  id: CommandId;
  label: string;
  shortcut: string;
  tooltip: string;
  section: string;
};

function formatShortcutToken(token: string): string {
  const trimmed = token.trim();
  if (trimmed.length === 1) {
    return describeCharacter(trimmed);
  }
  return trimmed;
}

export function formatCommandShortcut(shortcut: string): string {
  return shortcut
    .split('+')
    .map((token) => formatShortcutToken(token))
    .join('+');
}

export function isContextMenuShortcut(code: string, shiftKey: boolean): boolean {
  return code === 'ContextMenu' || code === 'Apps' || (shiftKey && code === 'F10');
}

export function opensActionMenu(code: string, shiftKey: boolean): boolean {
  return isContextMenuShortcut(code, shiftKey) || (shiftKey && code === 'KeyK');
}

/** Formats a palette/menu label as `Name: Key`. */
export function formatCommandMenuLabel(command: Pick<CommandDescriptor, 'label' | 'shortcut'>): string {
  if (!command.shortcut) return command.label;
  return `${command.label}: ${formatCommandShortcut(command.shortcut)}`;
}
