import reusableView from './fixtures/ordinary-interaction.json';
import { describe, it, expect, vi } from 'vitest';
import { createInitialState, type WorldItem } from '../state/gameState';
import { itemInteractionViewSchema } from '../network/protocol';
import { createConfirmationController } from '../input/confirmationController';
import { createInteractionController } from './interactionController';
import { closeItemSessionUi } from '../input/itemSessionLifecycle';
import { handleListControlKey } from '../input/listController';
import type { SoundPickerRequest } from '../input/soundLibraryController';
function setup(kind = 'whiteboard') {
  const state = createInitialState();
  state.player.identify('self');
  const item = { id: 'item', type: kind, title: 'Example', x: state.player.x, y: state.player.y, z: state.player.z, params: {}, version: 1, occupiedOffsets: [{ x: 0, y: 0 }] } as WorldItem;
  state.world.upsert('items', item);
  const status = vi.fn(), recordMessage = vi.fn(), send = vi.fn(), applyTextInputEdit = vi.fn();
  const confirmation = createConfirmationController({ state: state.ui, announceMenuEntry: status, updateStatus: status, blip: vi.fn(), cancel: vi.fn() });
  const pickers: SoundPickerRequest[] = [];
  const controller = createInteractionController({ state, send, status, recordMessage, confirm: confirmation.open, closeConfirmation: confirmation.close, blip: vi.fn(), cancel: vi.fn(), applyTextInputEdit, setReplaceTextOnNextType: vi.fn(),
    openSoundPicker: request => { pickers.push(request); state.ui.mode = 'soundLibrary'; return true; }, closeSoundPicker: () => true });
  const show = (view: unknown, requestId?: string, ok = true, message = '', sessionId = 'session') => {
    const projected = view ? itemInteractionViewSchema.parse(view) : null;
    controller.result({ type: 'item_interaction_result', sessionKind: 'interaction', itemId: 'item', requestId, ok, message, sessionId, view: projected, close: false });
    return projected;
  };
  const input = (code: string, key = '', shiftKey = false) => controller.handleInput(state.ui.mode, { code, key, shiftKey, ctrlKey: false });
  return { state, item, status, recordMessage, send, controller, show, input, confirmation, applyTextInputEdit, pickers };
}
const action = { id: 'write', data: {} };
const row = { id: 'add', label: 'Add message', tooltip: 'Write a message.', action, shortcut: 'Shift+Enter' };
const list = { id: 'messages', kind: 'list', title: 'Notes', rows: [row], commands: [row] };
const editor = { id: 'draft', kind: 'text', title: 'Message', maxLength: 17, submit: { id: 'save', data: { expected: 'original' } }, back: { id: 'read' }, value: 'Original', submitLabel: 'Write' };
describe('server-authored ordinary interactions', () => {
  it('uses the opening pending message only while that generic request is waiting', () => {
    vi.useFakeTimers();
    try {
      const t = setup();
      t.controller.open('item', { id: 'opaque.open', data: { token: 'offer' } }, { pendingMessage: 'Loading users...' });
      expect(t.send).toHaveBeenLastCalledWith(expect.objectContaining({ action: { id: 'opaque.open', data: { token: 'offer' } } }));
      vi.advanceTimersByTime(499);
      expect(t.status).not.toHaveBeenCalled();
      vi.advanceTimersByTime(1);
      expect(t.status.mock.calls).toEqual([['Loading users...']]);
      t.show(list, t.send.mock.lastCall![0].requestId);
      t.status.mockClear();
      vi.advanceTimersByTime(1000);
      expect(t.status).not.toHaveBeenCalled();
      t.input('Enter');
      vi.advanceTimersByTime(500);
      expect(t.status.mock.calls).toEqual([['Working...']]);
      t.controller.reset();
    } finally { vi.useRealTimers(); }
  });

  it.each(['opening', 'menu', 'back'] as const)('restores the invoking menu once when cancelling the %s', phase => {
    const t = setup();
    const onCancel = vi.fn(() => { t.state.ui.mode = 'itemManageOptions'; });
    t.controller.open('item', { id: 'opaque.open', data: {} }, { onCancel });
    if (phase !== 'opening') t.show({ ...list, ...(phase === 'back' ? { back: { id: 'opaque.back', data: { token: 'original' } } } : {}) }, t.send.mock.lastCall![0].requestId);
    t.input('Escape');
    if (phase === 'back') {
      expect(onCancel).not.toHaveBeenCalled();
      const request = t.send.mock.lastCall![0];
      expect(request.action).toEqual({ id: 'opaque.back', data: { token: 'original' } });
      t.controller.result({ type: 'item_interaction_result', sessionKind: 'interaction', itemId: 'item', sessionId: 'session', requestId: request.requestId, ok: true, message: '', view: null, close: true });
    }
    expect(onCancel).toHaveBeenCalledOnce();
    expect(t.state.ui.mode).toBe('itemManageOptions');
    t.input('Escape');
    expect(onCancel).toHaveBeenCalledOnce();
  });

  it('records a correlated successful close once without status speech or cancellation restoration', () => {
    const t = setup();
    const onCancel = vi.fn();
    t.controller.open('item', { id: 'opaque.open', data: {} }, { onCancel });
    t.show(list, t.send.mock.lastCall![0].requestId);
    t.input('Enter');
    const requestId = t.send.mock.lastCall![0].requestId;
    const result = { type: 'item_interaction_result' as const, sessionKind: 'interaction' as const, itemId: 'item', sessionId: 'session', requestId, ok: true, message: 'Action complete.', recordMessage: true, view: null, close: true };
    t.status.mockClear();
    t.controller.result({ ...result, requestId: 'stale' });
    expect(t.recordMessage).not.toHaveBeenCalled();
    expect(t.state.ui.mode).toBe('itemInteraction');
    t.controller.result(result);
    t.controller.result(result);
    expect(t.recordMessage.mock.calls).toEqual([['Action complete.']]);
    expect(t.status).not.toHaveBeenCalled();
    expect(onCancel).not.toHaveBeenCalled();
    expect(t.state.ui.mode).toBe('normal');
  });

  it('announces an ordinary menu title on entry and only the selected row on refresh and navigation', () => {
    const t = setup();
    const second = { ...row, id: 'second', label: 'Read notes' };
    t.show({ ...list, rows: [row, second], focus: 'second' });
    expect(t.status.mock.calls).toEqual([['Notes. Read notes.', false]]);
    t.status.mockClear();
    t.show({ ...list, rows: [row, second] });
    expect(t.status.mock.calls).toEqual([['Read notes']]);
    t.input('ArrowUp');
    expect(t.status).toHaveBeenLastCalledWith('Add message');
  });

  it('announces a Choose question and its selected default on every new round with a reused view id', () => {
    const t = setup('widget');
    const choices = ['Rock', 'Paper', 'Scissors'].map((label, index) => ({
      id: String(index), label, tooltip: '', action: { id: 'prompt.answer', data: { token: 'round-one', value: label } },
    }));
    const question = { id: 'rules.prompt.choose', kind: 'list', title: 'OK, Shoot.', rows: choices, focus: '1' };
    t.show(question);
    expect(t.status.mock.calls).toEqual([['OK, Shoot. Paper.', false]]);
    t.input('ArrowDown');
    expect(t.status).toHaveBeenLastCalledWith('Scissors');
    t.status.mockClear();
    t.show({ ...question, focus: '', rows: choices.map(row => ({ ...row, action: { ...row.action, data: { ...row.action.data, token: 'round-two' } } })) },
      undefined, true, '', 'next-session');
    expect(t.status.mock.calls).toEqual([['OK, Shoot. Rock.', false]]);
  });

  it('announces an Ask question politely and opens text entry immediately', () => {
    const t = setup('widget');
    t.show({ ...editor, id: 'rules.prompt.ask', title: 'What is your name?', value: '', submitLabel: 'Answer' });
    expect(t.status.mock.calls).toEqual([['Edit What is your name?: ', false]]);
    expect(t.controller.textEntry()?.submitLabel).toBe('Answer');
  });

  it('speaks a complete server opening message once and announces a newly opened nested menu', () => {
    const t = setup();
    t.show(list, undefined, true, 'Notes. Add message.');
    expect(t.status.mock.calls).toEqual([['Notes. Add message.']]);
    t.status.mockClear();
    t.show({ ...list, id: 'nested', title: 'Note actions' });
    expect(t.status.mock.calls).toEqual([['Note actions. Add message.', false]]);
  });

  it('offers a selected entry its actions menu and moves it with Alt+Up and Alt+Down', () => {
    const t = setup();
    const move = (direction: string) => ({ id: 'rules.move', data: { rule: 'b', direction } });
    const entry = (id: string, menu: Array<{ id: string; label: string; action: { id: string; data: Record<string, string> } }>) =>
      ({ id: `rule:${id}`, label: `Rule ${id}`, tooltip: '', action: { id: 'rules.menu', data: { rule: id } }, menu: menu.map(m => ({ ...m, tooltip: '' })) });
    const remove = { id: 'delete', label: 'Delete', action: { id: 'rules.delete', data: { rule: 'b' } } };
    t.show({ id: 'rules.list', kind: 'list', title: 'Rules', rows: [
      entry('a', []), entry('b', [{ id: 'up', label: 'Move up', action: move('up') }, remove]),
    ] });
    t.input('ArrowDown');
    expect(t.controller.commands().map(command => [command.label, command.shortcut])).toEqual([['Move up', 'Alt Up Arrow'], ['Delete', '']]);
    // The last entry cannot move down; Alt+Up sends the grid's move.
    t.controller.handleInput(t.state.ui.mode, { code: 'ArrowDown', key: '', shiftKey: false, ctrlKey: false, altKey: true });
    expect(t.status).toHaveBeenLastCalledWith('It cannot move further.');
    expect(t.send).not.toHaveBeenCalled();
    t.controller.handleInput(t.state.ui.mode, { code: 'ArrowUp', key: '', shiftKey: false, ctrlKey: false, altKey: true });
    expect(t.send).toHaveBeenLastCalledWith(expect.objectContaining({ action: move('up') }));
    // The grid confirms the new position and keeps the cursor on the moved entry.
    t.show({ id: 'rules.list', kind: 'list', title: 'Rules', focus: 'rule:b', rows: [entry('b', []), entry('a', [])] },
      t.send.mock.lastCall![0].requestId, true, 'Moved to 1.');
    expect(t.status).toHaveBeenLastCalledWith('Moved to 1.');
    t.input('Enter');
    expect(t.send).toHaveBeenLastCalledWith(expect.objectContaining({ action: { id: 'rules.menu', data: { rule: 'b' } } }));
  });

  it('passes a text view’s variables to the shared text entry', () => {
    const t = setup();
    const inserts = [{ label: 'actor', value: '{actor}', tooltip: 'Who caused it.' }];
    t.show({ ...editor, inserts });
    expect(t.controller.textEntry()?.inserts).toEqual(inserts);
  });

  it('picks a sound with the shared chooser and speaks a slow request once', () => {
    vi.useFakeTimers();
    try {
      const t = setup();
      const row = { id: 'sound', label: 'Sound, Spin', tooltip: 'The sound to play.', action: { id: 'rules.set', data: { field: 'arg:sound' } }, sound: { purpose: 'one-shot', value: 'sound:builtin-spin' } };
      t.show({ id: 'part', kind: 'list', title: 'Action', rows: [row] });
      t.input('Enter');
      expect(t.pickers[0]).toMatchObject({ title: 'Select Sound', purpose: 'one-shot', current: 'sound:builtin-spin' });
      t.pickers[0].onSelect!('sound:builtin-roll');
      expect(t.state.ui.mode).toBe('itemInteraction');
      expect(t.send).toHaveBeenLastCalledWith(expect.objectContaining({ action: row.action, value: 'sound:builtin-roll' }));
      t.status.mockClear();
      vi.advanceTimersByTime(499);
      expect(t.status).not.toHaveBeenCalled();
      vi.advanceTimersByTime(1);
      expect(t.status.mock.calls).toEqual([['Working...']]);
    } finally { vi.useRealTimers(); }
  });

  it('passes a sound row\'s purpose and named sources to the shared chooser', () => {
    const t = setup();
    const inserts = [{ label: 'Result', value: '{result}', tooltip: 'Play the library sound named by the result.' }];
    const row = { id: 'sound', label: 'Sound, Result', tooltip: 'The sound to play.', action: { id: 'rules.set', data: { field: 'arg:sound' } }, sound: { purpose: 'one-shot-playlist', value: '{result}', inserts } };
    t.show({ id: 'part', kind: 'list', title: 'Action', rows: [row] });
    t.input('Enter');
    expect(t.pickers[0]).toMatchObject({ title: 'Select Sound', purpose: 'one-shot-playlist', current: '{result}', inserts });
    t.pickers[0].onSelect!('{result}');
    expect(t.send).toHaveBeenLastCalledWith(expect.objectContaining({ action: row.action, value: '{result}' }));
  });

  it('opens a view on request, adjusts a row through the grid and speaks only the accepted value', () => {
    const t = setup();
    t.controller.open('item', { id: 'rules.list', data: { fresh: '1' } });
    const opened = t.send.mock.lastCall![0];
    expect(opened).toMatchObject({ type: 'item_interaction', itemId: 'item', action: { id: 'rules.list' } });
    const cooldown = { id: 'cooldown', label: 'Cooldown, 0', tooltip: 'Wait between runs.', action: { id: 'rules.set', data: {} }, adjust: { id: 'rules.set', data: { mode: 'adjust' } } };
    const save = { id: 'save', label: 'Save rule', tooltip: 'Save it.', action: { id: 'rules.save', data: {} } };
    const view = { id: 'rule', kind: 'list', title: 'Edit rule', rows: [cooldown, save] };
    t.show(view, opened.requestId, true, 'Edit rule. Cooldown, 0');
    expect(t.state.ui.mode).toBe('itemInteraction');
    t.input('ArrowRight');
    const adjusted = t.send.mock.lastCall![0];
    expect(adjusted).toMatchObject({ action: cooldown.adjust, value: 'next' });
    t.status.mockClear();
    t.show({ ...view, rows: [{ ...cooldown, label: 'Cooldown, 500' }, save] }, adjusted.requestId, true, '500');
    expect(t.status.mock.calls).toEqual([['500']]);
    t.input('ArrowDown');
    t.input('ArrowUp');
    expect(t.status).toHaveBeenLastCalledWith('Cooldown, 500');
  });

  it('reads a field row’s range and its current choice through the shared help', () => {
    const t = setup();
    const cooldown = { id: 'cooldown', label: 'Cooldown, 0', tooltip: 'Wait between runs.', action: { id: 'rules.set', data: {} },
      field: { valueType: 'number', value: '0', range: { min: 0, max: 3600000, step: 500 }, options: [] } };
    const kind = { id: 'kind', label: 'Kind, Say', tooltip: 'What this part does.', action: { id: 'rules.set', data: {} },
      field: { valueType: 'list', value: 'say', options: [{ id: 'say', label: 'Say', tooltip: 'Send a line of text.' }, { id: 'play', label: 'Play sound', tooltip: 'Play a sound.' }] } };
    t.show({ id: 'rule', kind: 'list', title: 'Edit rule', rows: [cooldown, kind] });
    t.input('Space');
    expect(t.status).toHaveBeenLastCalledWith(expect.stringContaining('Range: 0 to 3600000 step 500.'));
    t.input('ArrowDown');
    t.input('Space');
    // The current choice's own help, without the other choices.
    expect(t.status).toHaveBeenLastCalledWith('Send a line of text.');
  });

  it('preserves raw interaction text and consumes live limits through shared entry', () => {
    const t = setup(), projected = t.show({ ...editor, value: '  raw  ' })!;
    expect(t.controller.textEntry()?.value).toBe('  raw  '); projected.maxLength = 5;
    t.input('Enter'); expect(t.send).not.toHaveBeenCalled();
    expect(t.status).toHaveBeenLastCalledWith('Message must contain 0 to 5 characters.');
    projected.maxLength = 17; t.input('Enter');
    expect(t.send).toHaveBeenLastCalledWith(expect.objectContaining({ action: editor.submit, value: '  raw  ' }));
  });

  it('keeps action identity on in-place reorder and refuses a removed selection', () => {
    const t = setup(), second = { ...row, id: 'second', action: { id: 'second' } };
    const projected = t.show({ ...list, rows: [row, second] })!; t.input('ArrowDown'); projected.rows.reverse(); t.input('Enter');
    expect(t.send).toHaveBeenLastCalledWith(expect.objectContaining({ action: { id: 'second', data: {} } }));
    t.show({ ...list, rows: [row, second] }, 'interaction-1'); t.input('ArrowDown');
    // Current selection was retained by ID; remove it before another normal Enter.
    const current = t.show({ ...list, rows: [row, second] })!; current.rows.splice(current.rows.findIndex(candidate => candidate.id === 'add'), 1);
    const sent = t.send.mock.calls.length; t.input('Enter');
    expect(t.send).toHaveBeenCalledTimes(sent); expect(t.status).toHaveBeenLastCalledWith('This action is no longer available.');
  });

  it('retires the owned interaction confirmation and its old context commands on reset', () => {
    const t = setup(); t.show(list); const command = t.controller.commands()[0];
    t.show({ id: 'confirm', kind: 'confirm', title: 'Commit?', submit: { id: 'commit' } }); t.controller.reset(false);
    t.confirmation.handleInput('ArrowDown', ''); t.confirmation.handleInput('Enter', ''); command.run();
    expect(t.send).not.toHaveBeenCalled(); expect(t.state.ui.mode).toBe('normal');
  });
  it.each(['whiteboard', 'second-fixture'])('reuses list, text, confirmation and results for %s', kind => {
    const t = setup(kind);
    t.show(list);
    expect(t.state.ui.mode).toBe('itemInteraction');
    t.input('Space');
    expect(t.status).toHaveBeenLastCalledWith('Write a message.');
    t.input('Enter', '', true);
    expect(t.send).toHaveBeenLastCalledWith(expect.objectContaining({ action }));
    t.show(editor, 'interaction-1');
    expect(t.controller.textEntry()?.maxLength).toBe(17);
    t.input('KeyX', 'x');
    expect(t.applyTextInputEdit).toHaveBeenCalledWith('KeyX', 'x', 17, false, true);
    t.state.ui.nicknameInput = 'New';
    t.input('Enter');
    expect(t.send).toHaveBeenLastCalledWith(expect.objectContaining({ value: 'New', action: editor.submit }));
    t.show({ id: 'confirm', kind: 'confirm', title: 'Save?', message: 'Confirm this change?', submit: { id: 'commit' }, back: { id: 'read' } }, 'interaction-2');
    expect(t.state.ui.mode).toBe('confirmYesNo');
    t.confirmation.handleInput('Enter', ''); // No is the default, so no commit.
    expect(t.send).toHaveBeenLastCalledWith(expect.objectContaining({ action: { id: 'read', data: {} } }));
    t.show(list, 'interaction-3');
    expect(t.state.ui.mode).toBe('itemInteraction');
  });
  it('renders the same second-plugin fixture without a new item mode', () => { const t = setup('widget'); t.show(reusableView); t.input('Enter'); expect(t.send).toHaveBeenLastCalledWith(expect.objectContaining({ action: reusableView.rows[0].action })); });
  it('keeps drafts and opaque conflict context on rejection and ignores stale acknowledgements', () => {
    const t = setup();
    t.show(editor);
    t.state.ui.nicknameInput = 'My draft';
    t.input('Enter');
    t.show(list, 'wrong');
    expect(t.state.ui.mode).toBe('itemInteractionText');
    t.show(null, 'interaction-1', false, 'Changed.');
    expect(t.state.ui.nicknameInput).toBe('My draft');
    t.input('Enter');
    expect(t.send).toHaveBeenLastCalledWith(expect.objectContaining({ value: 'My draft', action: editor.submit }));
  });
  it('does not refresh text or confirmations after another visitor edits', () => {
    const t = setup();
    t.show(editor);
    t.controller.reconcile();
    expect(t.send).not.toHaveBeenCalled();
    t.item.params = { entries: [] };
    t.item.version++;
    t.controller.reconcile();
    expect(t.send).not.toHaveBeenCalled();
  });
  it('closes the owned confirmation when access is lost', () => {
    const t = setup();
    t.show({ id: 'erase', kind: 'confirm', title: 'Erase?', submit: { id: 'erase' } });
    t.state.world.remove('items', 'item');
    t.controller.reconcile();
    expect(t.state.ui.mode).toBe('confirmYesNo');
    t.controller.closed({ type: 'item_session_closed', kind: 'interaction', itemId: 'item', sessionId: 'session', reason: '' });
    expect(t.state.ui.mode).toBe('normal');
    t.confirmation.handleInput('ArrowDown', '');
    t.confirmation.handleInput('Enter', '');
    expect(t.send).not.toHaveBeenCalled();
  });
  it('restores stable selection after visiting a nested action or writer', () => {
    const t = setup();
    const first = { ...row, id: 'first', action: { id: 'first', data: {} } };
    const second = { ...row, id: 'second', action: { id: 'second', data: {} } };
    t.show({ ...list, rows: [first, second] });
    t.input('ArrowDown'); t.input('Enter');
    t.show({ ...list, id: 'actions', rows: [row] }, 'interaction-1');
    t.input('Enter'); t.show(editor, 'interaction-2');
    t.input('Escape'); t.show({ ...list, rows: [first, second] }, 'interaction-3');
    t.input('Enter');
    expect(t.send).toHaveBeenLastCalledWith(expect.objectContaining({ action: second.action }));
  });
  it('keeps stable selection across refreshed projections and closes on Escape', () => {
    const t = setup();
    t.show({ ...list, rows: [{ ...row, id: 'first' }, row] });
    t.input('ArrowDown');
    t.show({ ...list, rows: [{ ...row, id: 'new' }, { ...row, id: 'first' }, row] });
    t.input('Enter');
    expect(t.send).toHaveBeenLastCalledWith(expect.objectContaining({ action }));
    t.show(list, 'interaction-1');
    t.input('Escape');
    expect(t.state.ui.mode).toBe('normal');
  });
});


describe('authoritative interaction lifecycle', () => {
  it.each(['commandPalette', 'helpView'] as const)('Escape cannot return from %s to an ended session; stale closures preserve it', (mode) => {
    const t = setup(); t.show(list); t.state.ui.mode = mode;
    const routes = { mode, commandPaletteReturnMode: 'itemInteraction' as const, helpViewerReturnMode: 'itemInteraction' as const };
    const packet = { type: 'item_session_closed' as const, kind: 'interaction' as const, itemId: 'item', sessionId: 'old', reason: '' };
    expect(closeItemSessionUi(routes, ['itemInteraction'], t.controller.closed(packet))).toEqual(routes);
    const closed = closeItemSessionUi(routes, ['itemInteraction'], t.controller.closed({ ...packet, sessionId: 'session' }));
    expect(handleListControlKey('Escape', '', [row], 0, entry => entry.label).type).toBe('cancel');
    expect(mode === 'commandPalette' ? closed.commandPaletteReturnMode : closed.helpViewerReturnMode).toBe('normal');
    expect(closed.mode).toBe(mode === 'commandPalette' ? 'normal' : 'helpView');
  });
  it('retains a multisquare view until the matching server close, ignoring old sessions', () => {
    const t = setup('widget');
    t.item.endX = t.item.x + 2;
    t.show(list);
    t.state.player.applyPosition({ ...t.state.player.snapshot, x: t.state.player.x + 1 }); t.controller.reconcile();
    expect(t.state.ui.mode).toBe('itemInteraction');
    t.state.player.applyPosition({ ...t.state.player.snapshot, x: t.state.player.x + 20 }); t.controller.reconcile();
    expect(t.state.ui.mode).toBe('itemInteraction');
    t.controller.closed({ type: 'item_session_closed', kind: 'interaction', itemId: 'item', sessionId: 'old', reason: '' });
    expect(t.state.ui.mode).toBe('itemInteraction');
    t.controller.closed({ type: 'item_session_closed', kind: 'interaction', itemId: 'item', sessionId: 'session', reason: 'Unavailable.' });
    expect(t.state.ui.mode).toBe('normal');
    expect(t.send).not.toHaveBeenCalled();
    expect(t.status).toHaveBeenLastCalledWith('Unavailable.');
  });
  it('keeps a remote property draft when an older interaction is revoked', () => {
    const t = setup(); t.show(list);
    t.state.ui.mode = 'itemPropertyEdit'; t.state.ui.nicknameInput = 'Unsaved title'; t.state.ui.cursorPos = 4;
    t.controller.closed({ type: 'item_session_closed', kind: 'interaction', itemId: 'item', sessionId: 'session', reason: '' });
    expect(t.state.ui.mode).toBe('itemPropertyEdit'); expect(t.state.ui.nicknameInput).toBe('Unsaved title'); expect(t.state.ui.cursorPos).toBe(4);
  });
  it('does not refresh or reopen a background interaction over a property draft', () => {
    const t = setup(); t.show({ ...list, refresh: { id: 'read' } }); t.input('Enter');
    t.state.ui.mode = 'itemPropertyEdit'; t.state.ui.nicknameInput = 'Unsaved title';
    t.show(list, 'interaction-1');
    expect(t.state.ui.mode).toBe('itemPropertyEdit'); expect(t.state.ui.nicknameInput).toBe('Unsaved title');
    t.send.mockClear(); t.item.version++; t.controller.reconcile();
    expect(t.send).not.toHaveBeenCalled();
  });
  it('sends the session identity on action and exit, once only', () => {
    const t = setup(); t.show(list); t.input('Enter');
    expect(t.send).toHaveBeenLastCalledWith(expect.objectContaining({ sessionId: 'session' }));
    t.show(list, 'interaction-1'); t.input('Escape'); t.controller.reset();
    expect(t.send.mock.calls.filter(([packet]) => packet.type === 'item_session_exit')).toEqual([[{ type: 'item_session_exit', itemId: 'item', sessionId: 'session' }]]);
  });
});
