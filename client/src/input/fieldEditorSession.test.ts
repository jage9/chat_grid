import { describe, expect, it, vi } from 'vitest';
import { createFieldEditorSession } from './fieldEditorSession';
import type { PropertyControlMetadata } from './propertyControls';
import { applyTextInput } from './textInput';

// Kernel policy contracts; each migrated domain also exercises its real controller.
describe.each([
  { name: 'shared range normalization', numericAuthority: undefined },
  { name: 'server decimal normalization', numericAuthority: 'server' as const },
])('$name field session contract', ({ numericAuthority }) => {
  function setup() {
    const state = { nicknameInput: '', cursorPos: 0 }; const status = vi.fn(); const cue = vi.fn();
    const enter = vi.fn(), submit = vi.fn(() => true), cancel = vi.fn();
    let metadata: PropertyControlMetadata | undefined = { valueType: 'number', maxLength: 20, range: { min: 0.05, max: 1, step: 0.01 } };
    const editor = createFieldEditorSession({ state, status, cue, enter, setReplace: vi.fn(), text: vi.fn() });
    editor.open({ id: 'speed', label: 'Speed', value: 0.2, metadata: () => metadata, revision: 'shown', active: () => true,
      numericAuthority, submit, cancel, submitted: vi.fn() });
    return { editor, state, status, cue, enter, submit, cancel, project: (next?: PropertyControlMetadata) => { metadata = next; } };
  }
  it('shares signed mobile entry, held key feedback and server normalization policy', () => {
    const t = setup(); expect(t.editor.getTextEntry()).toMatchObject({ label: 'Speed', maxLength: 20 });
    t.status.mockClear(); t.cue.mockClear();
    t.editor.handle('ArrowUp', 'ArrowUp'); t.editor.handle('ArrowUp', 'ArrowUp');
    expect(t.status.mock.calls).toEqual([['0.21'], ['0.22']]); expect(t.cue.mock.calls).toEqual([[true], [true]]);
    t.project({ valueType: 'number', maxLength: 20, range: { min: -1, max: 1, step: 0.01 } });
    expect(t.editor.getTextEntry()?.inputMode).toBe('text');
    t.state.nicknameInput = '0.123'; t.editor.handle('Enter', 'Enter');
    expect(t.submit).toHaveBeenLastCalledWith(numericAuthority === 'server' ? 0.123 : 0.12, 'shown');
    t.status.mockClear(); t.cue.mockClear(); t.editor.confirm(0.12);
    expect(t.status.mock.calls).toEqual([['0.12']]); expect(t.cue.mock.calls).toEqual([[true]]);
  });
  it('preserves a rejected draft, reviews accepted state and retries only with reviewed revision', () => {
    const t = setup(); t.state.nicknameInput = '0.3'; t.editor.handle('Enter', 'Enter');
    t.status.mockClear(); t.cue.mockClear();
    t.editor.reject('Item changed. Review and retry.', 'new', 0.4);
    expect(t.state.nicknameInput).toBe('0.3');
    expect(t.status.mock.calls).toEqual([['Item changed. Review and retry.']]);
    expect(t.cue).toHaveBeenCalledExactlyOnceWith(false);
    t.editor.handle('Enter', 'Enter'); expect(t.submit).toHaveBeenLastCalledWith(0.3, 'new');
    t.editor.accepted();
    t.state.nicknameInput = 'invalid'; t.editor.handle('ArrowUp', 'ArrowUp');
    expect(t.state.nicknameInput).toBe('0.41');
  });
  it('retires deleted fields and delegated callbacks after reset or replacement', () => {
    const t = setup(); t.project(); t.editor.handle('Enter', 'Enter');
    expect(t.submit).not.toHaveBeenCalled(); expect(t.cancel).toHaveBeenCalledOnce();
    expect(t.status).toHaveBeenLastCalledWith('This property is no longer editable.');
    const select = vi.fn(), close = vi.fn(); let saved: ((value: string) => void) | undefined;
    t.editor.delegate<string>({ active: () => true, open: done => { saved = done; return close; }, select, cancel: vi.fn() });
    t.editor.reset(); saved!('old'); expect(close).toHaveBeenCalledOnce(); expect(select).not.toHaveBeenCalled();
  });
});

it('treats a delegated choice as a revision-bound field submission with informed rejection', () => {
  const state = { nicknameInput: '', cursorPos: 0 }, status = vi.fn();
  const editor = createFieldEditorSession({ state, status, cue: vi.fn(), enter: vi.fn(), setReplace: vi.fn(), text: vi.fn() });
  editor.submitChoice({ id: 'direction', active: () => true, submit: () => true });
  expect(editor.field).toBe('direction'); editor.reject('Door changed. Review and retry.', 'new', 'south');
  expect(status).toHaveBeenCalledExactlyOnceWith('Door changed. Review and retry.');
  editor.accepted(); expect(editor.reject('Later unrelated error.', 'another', 'east')).toBe(false);
});

it('does not restore an older submitted field after another field opens', () => {
  const state = { nicknameInput: '', cursorPos: 0 }, status = vi.fn();
  const editor = createFieldEditorSession({ state, status, cue: vi.fn(), enter: vi.fn(), setReplace: vi.fn(), text: vi.fn() });
  const field = { label: 'Name', value: 'old', metadata: () => ({ valueType: 'text' as const }),
    active: () => true, submit: () => true, cancel: vi.fn(), submitted: vi.fn() };
  editor.open({ ...field, id: 'first' }); editor.handle('Enter', 'Enter');
  editor.open({ ...field, id: 'second', value: 'new draft' });
  expect(editor.field).toBe('second'); expect(editor.submitted).toBe(false);
  expect(editor.reject('Late first error.', 'new')).toBe(false);
  expect(state.nicknameInput).toBe('new draft');
});

it('releases synchronous delegates without replacing a newer owner', () => {
  const editor = createFieldEditorSession({ state: { nicknameInput: '', cursorPos: 0 },
    status: vi.fn(), cue: vi.fn(), enter: vi.fn(), setReplace: vi.fn(), text: vi.fn() });
  const oldClose = vi.fn(), newClose = vi.fn();
  editor.delegate<string>({ active: () => true,
    open: select => { select('now'); return oldClose; },
    select: () => editor.delegate({ active: () => true, open: () => newClose, select: vi.fn(), cancel: vi.fn() }), cancel: vi.fn() });
  expect(oldClose).toHaveBeenCalledOnce(); expect(newClose).not.toHaveBeenCalled();
  editor.reset(); expect(newClose).toHaveBeenCalledOnce();
});

it('releases a delegated screen when its permission expires before its callback', () => {
  const editor = createFieldEditorSession({ state: { nicknameInput: '', cursorPos: 0 },
    status: vi.fn(), cue: vi.fn(), enter: vi.fn(), setReplace: vi.fn(), text: vi.fn() });
  let active = true; let select: ((value: string) => void) | undefined;
  const close = vi.fn(), selected = vi.fn();
  editor.delegate<string>({ active: () => active, open: callback => { select = callback; return close; }, select: selected, cancel: vi.fn() });
  active = false; select!('late'); editor.reset();
  expect(close).toHaveBeenCalledOnce(); expect(selected).not.toHaveBeenCalled();
});

it('types Space into text and reads help with Space on a number', () => {
  const state = { nicknameInput: '', cursorPos: 0 }, status = vi.fn();
  const text = (_code: string, key: string, limit: number) => {
    const typed = applyTextInput(key, state.nicknameInput, state.cursorPos, limit);
    state.nicknameInput = typed.newString; state.cursorPos = typed.newCursorPos;
  };
  const editor = createFieldEditorSession({ state, status, cue: vi.fn(), enter: vi.fn(), setReplace: vi.fn(), text });
  const open = (id: string, value: string | number, metadata: PropertyControlMetadata) => editor.open({
    id, label: id, value, metadata: () => metadata, active: () => true, submit: () => true, cancel: vi.fn(), submitted: vi.fn(), replace: false });
  open('Name', 'West', { valueType: 'text', maxLength: 50, tooltip: 'Name this stop.' });
  status.mockClear();
  editor.handle('Space', ' '); for (const letter of 'Entrance') editor.handle(`Key${letter.toUpperCase()}`, letter);
  expect(state.nicknameInput).toBe('West Entrance');
  expect(status.mock.calls.flat().join(' ')).not.toContain('Name this stop.');
  open('Speed', 10, { valueType: 'number', range: { min: 1, max: 100, step: 1 }, tooltip: 'Squares per second.' });
  status.mockClear(); editor.handle('Space', ' ');
  expect(status.mock.calls.flat().join(' ')).toContain('Squares per second.');
  expect(state.nicknameInput).toBe('10');
});
