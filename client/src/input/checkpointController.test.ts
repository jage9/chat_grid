import { describe, expect, it, vi } from 'vitest';
import { createInitialState } from '../state/gameState';
import { createCheckpointController } from './checkpointController';
import { createConfirmationController } from './confirmationController';
import type { CheckpointPreview, CheckpointSummary, CheckpointUi, IncomingMessage } from '../network/protocol';
import catalog from './checkpointUi.fixture.json';
const checkpointCatalog = catalog as unknown as Record<string, CheckpointUi>;

const action = (id: string, data: Record<string, string> = {}) => ({ kind: 'interaction' as const, action: { id, data } });
const checkpoint: CheckpointSummary = { id: 'saved', label: 'Before remodel', displayLabel: 'Before remodel, 3 items, 2 walls, 1 regions', tooltip: 'Saved by Builder. Press Enter to preview changes.', previewAction: { id: 'preview', label: 'Before remodel', tooltip: 'Preview', executor: action('preview', { checkpointId: 'saved' }) }, createdAt: 1_790_000_000_000, createdBy: 'Builder', counts: { items: 3, structures: 2, regions: 1 } };
const preview: CheckpointPreview = { checkpoint, worldRevision: 'current-revision', changes: { items: { added: 1, removed: 2, modified: 1 } }, warnings: ['External media may have changed.'], summary: 'items: 1 added, 2 removed, 1 modified. External media may have changed.', confirmationPrompt: 'Restore Before remodel for everyone?', restoreAction: { id: 'restore', label: 'Restore this checkpoint', tooltip: 'Replace the authored world for everyone. A recovery checkpoint is saved before restore.', executor: action('restore', { checkpointId: 'saved', worldRevision: 'current-revision' }) } };
function setup(permissions = ['capture', 'view', 'restore']) {
  const state = createInitialState();
  state.session.checkpointUi = permissions.length === 3 ? checkpointCatalog.all : checkpointCatalog.viewOnly;
  const send = vi.fn();
  const updateStatus = vi.fn();
  const announceMenuEntry = vi.fn();
  const confirmation = createConfirmationController({ state: state.ui, announceMenuEntry, updateStatus, blip: vi.fn(), cancel: vi.fn() });
  const back = vi.fn();
  const controller = createCheckpointController({ state, send, updateStatus, announceMenuEntry, blip: vi.fn(), confirm: vi.fn(), cancel: vi.fn(), applyTextInputEdit: vi.fn(), setReplaceTextOnNextType: vi.fn(), openOptionSelector: vi.fn(), openConfirmation: confirmation.open, closeConfirmation: confirmation.close }, back);
  controller.open();
  const key = (code: string, value = code) => controller.handleInput(code, value);
  const result = (message: Extract<IncomingMessage, { type: 'checkpoint_result' }>) => controller.result({ ...message, requestId: (send.mock.calls.at(-1)?.[0] as { requestId: string }).requestId });
  return { controller, state, send, updateStatus, announceMenuEntry, confirmation, key, back, result };
}
function browse(test: ReturnType<typeof setup>) {
  test.key('ArrowDown');
  test.key('Enter');
  test.result({ type: 'checkpoint_result', ok: true, action: 'list', message: '', checkpoints: [checkpoint], page: 0, hasNext: false });
  test.key('Enter');
  test.result({ type: 'checkpoint_result', ok: true, action: 'preview', message: '', preview });
}

it('preserves a rejected checkpoint label for retry with live metadata and mobile limits', () => {
  const t = setup(); t.key('Enter'); t.state.ui.nicknameInput = 'My saved draft'; t.key('Enter');
  t.result({ type: 'checkpoint_result', action: 'capture', ok: false, message: 'Checkpoint storage is busy. Try again.' });
  expect(t.state.ui.mode).toBe('checkpointLabel'); expect(t.controller.getTextEntry()).toMatchObject({ label: 'Checkpoint label', value: 'My saved draft', maxLength: 100 });
  t.key('Enter'); expect(t.send.mock.lastCall![0]).toMatchObject({ intent: { id: 'capture', data: {} }, value: 'My saved draft' });
  t.updateStatus.mockClear(); t.result({ type: 'checkpoint_result', action: 'capture', ok: true, message: 'Saved.' });
  expect(t.updateStatus.mock.calls).toEqual([['Saved.']]);
});

it('rechecks projected checkpoint text limits and capture access from the open label editor', () => {
  const t = setup(); t.state.session.checkpointUi = structuredClone(checkpointCatalog.all); t.key('Enter');
  t.state.session.checkpointUi.labelField.maxLength = 3; t.state.ui.nicknameInput = 'Too long'; t.key('Enter');
  expect(t.updateStatus).toHaveBeenLastCalledWith('Checkpoint label must contain 0 to 3 characters.'); expect(t.send).not.toHaveBeenCalled();
  t.state.session.checkpointUi = checkpointCatalog.viewOnly; t.key('Enter'); expect(t.state.ui.mode).toBe('checkpointMenu'); expect(t.send).not.toHaveBeenCalled();
});

it('preserves checkpoint home identity when the projected menu reorders in place', () => {
  const t = setup(); t.state.session.checkpointUi = structuredClone(checkpointCatalog.all); t.controller.open(); t.key('ArrowDown');
  t.state.session.checkpointUi.pages.home.reverse(); t.key('Enter');
  expect(t.send.mock.lastCall![0]).toMatchObject({ intent: { id: 'list' } });
});

describe('manual checkpoint controls', () => {
  it('echoes a server offered checkpoint intent without branching on its row id', () => {
    const test = setup();
    const ui = structuredClone(checkpointCatalog.all);
    ui.pages.home[1].executor = action('archive', { opaque: 'kept' });
    test.state.session.checkpointUi = ui;
    test.controller.open(); test.key('ArrowDown'); test.key('Enter');
    expect(test.send.mock.lastCall![0]).toMatchObject({ type: 'checkpoint_action', intent: { id: 'archive', data: { opaque: 'kept' } } });
  });

  it('dispatches an ordinary server interaction offered in the checkpoint preview', () => {
    const test = setup();
    const ui = structuredClone(checkpointCatalog.all);
    const executor = action('compare-inventory', { checkpoint: 'opaque' });
    ui.pages.preview.push({ id: 'compare', label: 'Compare inventory', tooltip: '', executor });
    test.state.session.checkpointUi = ui;
    browse(test);
    test.key('ArrowDown'); test.key('ArrowDown');
    expect(test.updateStatus).toHaveBeenLastCalledWith('Compare inventory');
    test.key('Enter');
    expect(test.send.mock.lastCall![0]).toMatchObject({ type: 'checkpoint_action', intent: executor.action });
  });

  it('reports an unknown checkpoint client adapter', () => {
    const test = setup();
    const ui = structuredClone(checkpointCatalog.all);
    ui.pages.home[0].presentation = undefined;
    ui.pages.home[0].executor = { kind: 'client', adapter: 'checkpoint.future' };
    test.state.session.checkpointUi = ui;
    test.controller.open(); test.key('Enter');
    expect(test.updateStatus).toHaveBeenLastCalledWith('This checkpoint action needs a newer web app.');
    expect(test.send).not.toHaveBeenCalled();
  });
  it('follows server order and copy and withdraws a pending restore confirmation', () => {
    const test = setup();
    test.state.session.checkpointUi = { ...checkpointCatalog.all, pages: { ...checkpointCatalog.all.pages, home: [{ ...checkpointCatalog.all.pages.home[1], label: 'Grid archives', tooltip: 'Grid browse help' }] } };
    test.controller.open();
    expect(test.announceMenuEntry).toHaveBeenLastCalledWith('World checkpoints', 'Grid archives');
    test.state.session.checkpointUi = checkpointCatalog.all;
    test.controller.open();
    browse(test);
    test.key('ArrowDown'); test.key('Enter');
    test.state.session.checkpointUi = checkpointCatalog.viewOnly;
    test.controller.reconcileAccess();
    expect(test.state.ui.mode).toBe('checkpointPreview');
    test.confirmation.handleInput('ArrowDown', 'ArrowDown');
    test.confirmation.handleInput('Enter', 'Enter');
    expect(test.send.mock.calls.some(([packet]) => packet.type === 'checkpoint_action' && (packet as { intent?: { id?: string } }).intent?.id === 'restore')).toBe(false);
  });

  it('discards an in-flight preview after view access is revoked and can reopen after regrant', () => {
    const test = setup();
    test.key('ArrowDown'); test.key('Enter');
    test.result({ type: 'checkpoint_result', action: 'list', ok: true, message: '', checkpoints: [checkpoint], page: 0 });
    test.key('Enter');
    const requestId = test.send.mock.lastCall![0].requestId;
    test.state.session.checkpointUi = checkpointCatalog.captureOnly;
    test.controller.reconcileAccess();
    test.controller.result({ type: 'checkpoint_result', requestId, action: 'preview', ok: true, message: '', preview });
    expect(test.state.ui.mode).toBe('checkpointMenu');
    test.state.session.checkpointUi = checkpointCatalog.all;
    test.controller.open();
    test.key('ArrowDown'); test.key('Enter');
    expect(test.send.mock.lastCall![0]).toMatchObject({ intent: { id: 'list' } });
  });
  it('lets Escape abandon a pending list and ignores its result after a new request', () => {
    const test = setup();
    test.key('ArrowDown');
    test.key('Enter');
    const staleId = test.send.mock.calls.at(-1)?.[0].requestId;
    test.key('Escape');
    expect(test.state.ui.mode).toBe('checkpointMenu');
    test.key('ArrowDown');
    test.key('Enter');
    test.controller.result({ type: 'checkpoint_result', requestId: staleId, ok: true, action: 'list', message: '', checkpoints: [checkpoint] });
    expect(test.announceMenuEntry).not.toHaveBeenLastCalledWith('Checkpoints', expect.anything());
    test.result({ type: 'checkpoint_result', ok: true, action: 'list', message: '', checkpoints: [], page: 0,
      checkpointUi: { ...checkpointCatalog.all, pages: { ...checkpointCatalog.all.pages, list: checkpointCatalog.all.pages.list.filter(row => row.id !== 'next') } } });
    expect(test.announceMenuEntry).toHaveBeenLastCalledWith('Checkpoints', 'No saved checkpoints.');
    test.key('Space', ' ');
    expect(test.updateStatus).toHaveBeenLastCalledWith('Save a checkpoint to preserve the current world for a later restore.');
    const requestCount = test.send.mock.calls.length;
    test.key('Enter');
    expect(test.send).toHaveBeenCalledTimes(requestCount);
    test.key('Escape');
    expect(test.state.ui.mode).toBe('checkpointMenu');
  });
  it('ignores pending results after a world reset while preserving restore completion feedback', () => {
    const test = setup();
    browse(test);
    test.key('ArrowDown');
    test.key('Enter');
    test.confirmation.handleInput('ArrowDown', 'ArrowDown');
    test.confirmation.handleInput('Enter', 'Enter');
    test.controller.reset(true);
    test.state.ui.mode = 'normal';
    test.result({ type: 'checkpoint_result', action: 'restore', ok: true, message: 'Restored, durability unconfirmed.' });
    expect(test.state.ui.mode).toBe('normal');
    expect(test.updateStatus).toHaveBeenLastCalledWith('Restored, durability unconfirmed.');
    test.controller.open();
    test.key('ArrowDown');
    test.key('Enter');
    test.controller.reset();
    test.state.ui.mode = 'normal';
    test.result({ type: 'checkpoint_result', action: 'list', ok: true, message: '', checkpoints: [checkpoint] });
    expect(test.state.ui.mode).toBe('normal');
  });
  it('captures a label through text entry and waits for durable success', () => {
    const test = setup();
    test.key('Enter');
    expect(test.state.ui.mode).toBe('checkpointLabel');
    test.state.ui.nicknameInput = 'Before remodel';
    test.key('Enter');
    expect(test.send).toHaveBeenCalledWith({ type: 'checkpoint_action', requestId: expect.any(String), intent: { id: 'capture', data: {} }, value: 'Before remodel' });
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
    expect(test.send.mock.calls.some(([packet]) => packet.type === 'checkpoint_action' && (packet as { intent?: { id?: string } }).intent?.id === 'restore')).toBe(false);
    test.key('Enter');
    test.confirmation.handleInput('ArrowDown', 'ArrowDown');
    test.confirmation.handleInput('Enter', 'Enter');
    expect(test.send).toHaveBeenLastCalledWith({ type: 'checkpoint_action', requestId: expect.any(String), intent: { id: 'restore', data: { checkpointId: 'saved', worldRevision: 'current-revision' } } });
    const refreshed = { ...preview, worldRevision: 'new-revision', summary: 'A new item will be removed.', restoreAction: { ...preview.restoreAction!, executor: action('restore', { checkpointId: 'saved', worldRevision: 'new-revision' }) } };
    test.updateStatus.mockClear();
    test.result({ type: 'checkpoint_result', ok: false, action: 'restore', message: 'World changed. Review and retry.', preview: refreshed });
    expect(test.state.ui.mode).toBe('checkpointPreview');
    expect(test.updateStatus).toHaveBeenCalledExactlyOnceWith('World changed. Review and retry.');
    test.key('ArrowUp'); test.key('Space', ' ');
    expect(test.updateStatus).toHaveBeenLastCalledWith(refreshed.summary);
    test.key('ArrowDown'); test.key('Enter');
    test.confirmation.handleInput('ArrowDown', 'ArrowDown');
    test.confirmation.handleInput('Enter', 'Enter');
    expect(test.send.mock.lastCall![0]).toMatchObject({ intent: { id: 'restore', data: { checkpointId: 'saved', worldRevision: 'new-revision' } } });
  });
  it('pages explicitly and hides capture and restore from view-only users', () => {
    const test = setup(['view']);
    expect(test.announceMenuEntry).toHaveBeenLastCalledWith('World checkpoints', 'Browse checkpoints');
    test.key('Enter');
    test.result({ type: 'checkpoint_result', ok: true, action: 'list', message: '', checkpoints: [checkpoint], page: 0, hasNext: true });
    test.key('ArrowDown');
    test.key('Enter');
    expect(test.send).toHaveBeenLastCalledWith({ type: 'checkpoint_action', requestId: expect.any(String), intent: { id: 'list', data: { page: '1' } } });
    test.result({ type: 'checkpoint_result', ok: true, action: 'list', message: '', checkpoints: [checkpoint], page: 1, hasNext: false });
    test.key('Enter');
    test.result({ type: 'checkpoint_result', ok: true, action: 'preview', message: '', preview });
    test.key('ArrowDown');
    test.key('Enter');
    expect(test.send.mock.calls.some(([packet]) => packet.type === 'checkpoint_action' && (packet as { intent?: { id?: string } }).intent?.id === 'restore')).toBe(false);
    test.key('Escape');
    expect(test.state.ui.mode).toBe('checkpointList');
  });
});
