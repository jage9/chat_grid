import { expect, it, vi } from 'vitest';
import { insertAtCursor, insertCommands } from './textInserts';

it('inserts a variable at the cursor and refuses when the field is full', () => {
  const state = { nicknameInput: 'Hi !', cursorPos: 3 };
  const feedback = { status: vi.fn(), cancel: vi.fn(), setReplaceTextOnNextType: vi.fn() };
  const actor = { label: 'actor', value: '{actor}', tooltip: 'Who used it.' };
  const [command] = insertCommands([actor], insert => insertAtCursor(state, insert, 20, feedback));
  expect(command).toMatchObject({ label: 'actor', tooltip: 'Who used it.', section: 'Variables' });
  command.run();
  expect(state).toEqual({ nicknameInput: 'Hi {actor}!', cursorPos: 10 });
  expect(feedback.status).toHaveBeenLastCalledWith('actor inserted.');
  expect(insertAtCursor(state, actor, 12, feedback)).toBe(false);
  expect(feedback.status).toHaveBeenLastCalledWith('No room for actor.');
  expect(state.nicknameInput).toBe('Hi {actor}!');
});
