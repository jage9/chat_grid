import type { CommandDescriptor } from './commandTypes';

/** Text a field offers to insert at the cursor, such as a variable. */
export type TextInsert = { label: string; value: string; tooltip?: string };

type TextState = { nicknameInput: string; cursorPos: number };
type Feedback = { status: (message: string) => void; cancel: () => void; setReplaceTextOnNextType: (value: boolean) => void };

/** Insert at the cursor when it fits the field's limit; the draft stays on the device. */
export function insertAtCursor(state: TextState, insert: TextInsert, maxLength: number, feedback: Feedback): boolean {
  if (Array.from(state.nicknameInput).length + Array.from(insert.value).length > maxLength) {
    feedback.status(`No room for ${insert.label}.`);
    feedback.cancel();
    return false;
  }
  state.nicknameInput = state.nicknameInput.slice(0, state.cursorPos) + insert.value + state.nicknameInput.slice(state.cursorPos);
  state.cursorPos += insert.value.length;
  feedback.setReplaceTextOnNextType(false);
  feedback.status(`${insert.label} inserted.`);
  return true;
}

/** List a text field's inserts as Variables commands for the shared command menu. */
export function insertCommands(inserts: readonly TextInsert[], run: (insert: TextInsert) => void): Array<CommandDescriptor & { run: () => void }> {
  return inserts.map(insert => ({ id: `insert:${insert.value}`, label: insert.label, tooltip: insert.tooltip ?? '', shortcut: '', section: 'Variables', run: () => run(insert) }));
}
