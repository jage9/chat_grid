import { describe, expect, it, vi } from 'vitest';
import { createInitialState } from '../state/gameState';
import { createCheckpointController } from './checkpointController';
import { createOptionSelector } from './optionSelector';
import type { CheckpointPreview, CheckpointSummary, CheckpointUi, IncomingMessage } from '../network/protocol';

const checkpoint: CheckpointSummary = { id: 'saved', label: 'Before remodel', createdAt: 1_790_000_000_000, createdBy: 'Builder', counts: { items: 3, structures: 2, regions: 1 }, displayName: 'Before remodel', countsText: '3 items, 2 walls, 1 regions', tooltip: 'Saved by Builder. Press Enter to preview changes.' };
const preview: CheckpointPreview = { checkpoint, worldRevision: 'current-revision', changes: { items: { added: 1, removed: 2, modified: 1 } }, warnings: ['External media may have changed.'], summary: 'items: 1 added, 2 removed, 1 modified. External media may have changed.', rows: [{id:'summary',label:'Preview changes',tooltip:'Grid comparison'}, {id:'restore',label:'Restore this checkpoint',tooltip:'A recovery checkpoint is saved before restore.'}], confirmationPrompt: 'Restore this checkpoint for everyone?', confirmationRows: [{id:'no',label:'No'}, {id:'yes',label:'Yes'}] };
function controls(permissions: string[]): CheckpointUi {
  return { title: 'World checkpoints', listTitle: 'Checkpoints', previewTitle: 'Checkpoint preview', confirmTitle: 'Confirm world restore',
    allowedActions: permissions.flatMap(permission => permission === 'view' ? ['list','preview'] : [permission]),
    homeRows: [...(permissions.includes('capture') ? [{id:'save',label:'Save checkpoint'}] : []), ...(permissions.includes('view') ? [{id:'browse',label:'Browse checkpoints'}] : [])],
    labelField: { title:'Save checkpoint',label:'Checkpoint label',prompt:'Checkpoint label. Enter saves.',maxLength:17 },
  };
}
function setup(permissions = ['capture', 'view', 'restore']) {
  const state = createInitialState();
  state.checkpointUi = controls(permissions);
  const send = vi.fn();
  const updateStatus = vi.fn();
  const announceMenuEntry = vi.fn();
  const confirmation = createOptionSelector({ state, announceMenuEntry, updateStatus, blip: vi.fn(), cancel: vi.fn() });
  const applyTextInputEdit = vi.fn();
  const back = vi.fn();
  const controller = createCheckpointController({ state, send, updateStatus, announceMenuEntry, hasPermission: () => false, blip: vi.fn(), confirm: vi.fn(), cancel: vi.fn(), applyTextInputEdit, setReplaceTextOnNextType: vi.fn(), openOptionSelector: confirmation.open, openConfirmation: vi.fn() }, back);
  controller.open();
  const key = (code: string, value = code) => controller.handleInput(code, value);
  const result = (message: Extract<IncomingMessage, { type: 'checkpoint_result' }>) => controller.result({ ...message, requestId: send.mock.calls.at(-1)?.[0].requestId });
  return { controller, state, send, updateStatus, announceMenuEntry, confirmation, key, back, result, applyTextInputEdit };
}
function browse(test: ReturnType<typeof setup>) {
  test.key('ArrowDown');
  test.key('Enter');
  test.result({ type: 'checkpoint_result', ok: true, action: 'list', message: '', checkpoints: [checkpoint], page: 0, hasNext: false });
  test.key('Enter');
  test.result({ type: 'checkpoint_result', ok: true, action: 'preview', message: '', preview });
}

describe('manual checkpoint controls', () => {
  it('lets Escape abandon a pending list and ignores its result after a new request', () => {
    const test = setup();
    test.key('ArrowDown');
    test.key('Enter');
    const staleId = test.send.mock.calls.at(-1)?.[0].requestId;
    test.key('Escape');
    expect(test.state.mode).toBe('checkpointMenu');
    test.key('ArrowDown');
    test.key('Enter');
    test.controller.result({ type: 'checkpoint_result', requestId: staleId, ok: true, action: 'list', message: '', checkpoints: [checkpoint] });
    expect(test.announceMenuEntry).not.toHaveBeenLastCalledWith('Checkpoints', expect.anything());
    test.result({ type: 'checkpoint_result', ok: true, action: 'list', message: '', checkpoints: [], page: 0, navigationRows: [{id:'empty',label:'No saved checkpoints.',tooltip:'Escape returns to World checkpoints.'}] });
    expect(test.announceMenuEntry).toHaveBeenLastCalledWith('Checkpoints', 'No saved checkpoints.');
    test.key('Space', ' ');
    expect(test.updateStatus).toHaveBeenLastCalledWith('Escape returns to World checkpoints.');
    const requestCount = test.send.mock.calls.length;
    test.key('Enter');
    expect(test.send).toHaveBeenCalledTimes(requestCount);
    test.key('Escape');
    expect(test.state.mode).toBe('checkpointMenu');
  });
  it('ignores pending results after a world reset while preserving restore completion feedback', () => {
    const test = setup();
    browse(test);
    test.key('ArrowDown');
    test.key('Enter');
    test.confirmation.handleInput('ArrowDown', 'ArrowDown');
    test.confirmation.handleInput('Enter', 'Enter');
    test.controller.reset(true);
    test.state.mode = 'normal';
    test.result({ type: 'checkpoint_result', action: 'restore', ok: true, message: 'Restored, durability unconfirmed.' });
    expect(test.state.mode).toBe('normal');
    expect(test.updateStatus).toHaveBeenLastCalledWith('Restored, durability unconfirmed.');
    test.controller.open();
    test.key('ArrowDown');
    test.key('Enter');
    test.controller.reset();
    test.state.mode = 'normal';
    test.result({ type: 'checkpoint_result', action: 'list', ok: true, message: '', checkpoints: [checkpoint] });
    expect(test.state.mode).toBe('normal');
  });
  it('captures a label through text entry and waits for durable success', () => {
    const test = setup();
    test.key('Enter');
    expect(test.state.mode).toBe('checkpointLabel');
    test.key('KeyX', 'x');
    expect(test.applyTextInputEdit).toHaveBeenLastCalledWith('KeyX', 'x', 17, false, true);
    test.state.nicknameInput = 'Before remodel';
    test.key('Enter');
    expect(test.send).toHaveBeenCalledWith({ type: 'checkpoint_action', requestId: expect.any(String), action: 'capture', label: 'Before remodel' });
    expect(test.updateStatus).not.toHaveBeenCalledWith('Checkpoint saved.');
    test.result({ type: 'checkpoint_result', action: 'capture', ok: true, message: 'Checkpoint saved.' });
    expect(test.updateStatus).toHaveBeenLastCalledWith('Checkpoint saved.');
  });
  it('previews changes and uses the shared default-No restore confirmation', () => {
    const test = setup();
    browse(test);
    expect(test.updateStatus).toHaveBeenLastCalledWith(expect.stringContaining('items: 1 added, 2 removed, 1 modified'));
    test.key('ArrowDown');
    test.key('Space', ' ');
    expect(test.updateStatus).toHaveBeenLastCalledWith(expect.stringContaining('recovery checkpoint'));
    test.key('Enter');
    test.confirmation.handleInput('Enter', 'Enter');
    expect(test.send.mock.calls.some(([packet]) => packet.action === 'restore')).toBe(false);
    test.key('ArrowDown');
    test.key('Enter');
    test.confirmation.handleInput('ArrowDown', 'ArrowDown');
    test.confirmation.handleInput('Enter', 'Enter');
    expect(test.send).toHaveBeenLastCalledWith({ type: 'checkpoint_action', requestId: expect.any(String), action: 'restore', checkpointId: 'saved', worldRevision: 'current-revision' });
    test.result({ type: 'checkpoint_result', ok: false, action: 'restore', message: 'World changed. Review the new preview.', preview: { ...preview, worldRevision: 'new-revision' } });
    expect(test.state.mode).toBe('checkpointPreview');
    expect(test.updateStatus).toHaveBeenLastCalledWith('World changed. Review the new preview.');
  });
  it('pages explicitly and hides capture and restore from view-only users', () => {
    const test = setup(['view']);
    expect(test.announceMenuEntry).toHaveBeenLastCalledWith('World checkpoints', 'Browse checkpoints');
    test.key('Enter');
    test.result({ type: 'checkpoint_result', ok: true, action: 'list', message: '', checkpoints: [checkpoint], page: 0, hasNext: true, navigationRows: [{id:'next',label:'Next collection',tooltip:'Grid page size can change.'}] });
    test.key('ArrowDown');
    test.key('Enter');
    expect(test.send).toHaveBeenLastCalledWith({ type: 'checkpoint_action', requestId: expect.any(String), action: 'list', page: 1 });
    test.result({ type: 'checkpoint_result', ok: true, action: 'list', message: '', checkpoints: [checkpoint], page: 1, hasNext: false });
    test.key('Enter');
    test.result({ type: 'checkpoint_result', ok: true, action: 'preview', message: '', preview });
    test.key('ArrowDown');
    test.key('Enter');
    expect(test.send.mock.calls.some(([packet]) => packet.action === 'restore')).toBe(false);
    test.key('Escape');
    expect(test.state.mode).toBe('checkpointList');
  });
});
