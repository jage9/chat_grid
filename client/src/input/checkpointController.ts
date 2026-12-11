import type { CheckpointPreview, CheckpointSummary, IncomingMessage } from '../network/protocol';
import type { WorldBuilderDeps } from './worldBuilderController';
import { createMenuCursor } from './menuCursor';
import { createFieldEditorSession } from './fieldEditorSession';
import type { ConfirmationRequest } from './confirmationController';
import { dispatchContextAction } from './contextActionDispatcher';
import type { ContextActionExecutor } from '../network/domains/common';
import { createPendingAnnouncement } from './pendingAnnouncement';

type Row = { id: string; label: string; tooltip?: string; executor?: ContextActionExecutor; presentation?: 'input' | 'readout' | 'confirm' | 'empty'; capability?: Permission };
type Permission = 'capture' | 'view' | 'restore';

/** Manual checkpoint capture, browsing, comparison and confirmed restore. */
export function createCheckpointController(deps: WorldBuilderDeps, back: () => void) {
  const homeNavigation = createMenuCursor(), listNavigation = createMenuCursor(), previewNavigation = createMenuCursor();
  const navigation = () => deps.state.ui.mode === 'checkpointList' ? listNavigation : deps.state.ui.mode === 'checkpointPreview' ? previewNavigation : homeNavigation;
  let checkpoints: CheckpointSummary[] = [];
  let pageOptions: Row[] = [];
  let preview: CheckpointPreview | null = null;
  let waiting = false;
  let sequence = 0;
  let pending: { permission: Permission; requestId: string } | null = null;
  const progress = createPendingAnnouncement(deps.updateStatus);
  let restoreCompletion: string | null = null;
  let restoreDialog: ConfirmationRequest | null = null;
  const fieldEditor = createFieldEditorSession({ state: deps.state.ui, status: deps.updateStatus,
    cue: ok => ok ? deps.confirm() : deps.cancel(), text: deps.applyTextInputEdit, setReplace: deps.setReplaceTextOnNextType,
    enter: () => { deps.state.ui.mode = 'checkpointLabel'; } });
  const rowsFor = (page: string): Row[] => deps.state.session.checkpointUi?.pages[page] ?? [];
  const title = (page: string): string => deps.state.session.checkpointUi?.titles[page] ?? '';
  function allowed(action: Permission): boolean {
    return Object.values(deps.state.session.checkpointUi?.pages ?? {}).some(rows => rows.some(row => row.capability === action));
  }

  function reset(worldRestored = false) {
    fieldEditor.reset();
    homeNavigation.reset(); listNavigation.reset(); previewNavigation.reset();
    restoreDialog = null;
    restoreCompletion = worldRestored && pending?.permission === 'restore' ? pending.requestId : null;
    pending = null;
    progress.cancel();
    waiting = false;
    preview = null;
    checkpoints = [];
    pageOptions = [];
  }
  function request(executor: Row['executor'], permission: Permission, value?: string): boolean {
    if (!allowed(permission)) { reconcileAccess(); return false; }
    let sent = false;
    dispatchContextAction(executor, {
      client: () => false,
      interaction: offered => {
        const requestId = `checkpoint-${++sequence}`;
        pending = { permission, requestId };
        waiting = true;
        progress.start(offered.pendingMessage ?? 'Working...', () => pending?.requestId === requestId);
        deps.send({ type: 'checkpoint_action', intent: offered.action, value, requestId });
        sent = true;
      },
      unsupported: () => { deps.updateStatus('This checkpoint action needs a newer web app.'); deps.cancel(); },
    });
    return sent;
  }

  const menuRows = () => rowsFor('home');
  function open(announce = true) {
    reset();
    const rows = menuRows();
    homeNavigation.open(rows);
    if (!rows.length) { back(); return; }
    deps.state.ui.mode = 'checkpointMenu';
    if (announce) deps.announceMenuEntry(title('home'), rows[0].label);
  }
  function label(checkpoint: CheckpointSummary): string {
    const time = new Intl.DateTimeFormat(undefined, { dateStyle: 'medium', timeStyle: 'long' }).format(checkpoint.createdAt);
    return `${checkpoint.displayLabel}, ${time}`;
  }
  function listRows(): Row[] {
    if (!allowed('view')) return [];
    const rows: Row[] = checkpoints.map((checkpoint) => ({ id: checkpoint.id, label: label(checkpoint), tooltip: checkpoint.tooltip, executor: checkpoint.previewAction?.executor, capability: 'view' }));
    rows.push(...pageOptions.filter(row => row.presentation !== 'empty' || rows.length === 0));
    return rows;
  }
  function showList() {
    deps.state.ui.mode = 'checkpointList';
    const rows = listRows();
    navigation().reconcile(rows);
    deps.announceMenuEntry(title('list'), rows[navigation().index]?.label ?? '');
  }
  function previewRows(): Row[] {
    return rowsFor('preview').map(row => row.presentation === 'readout' ? { ...row, tooltip: preview?.summary ?? row.tooltip }
      : row.presentation === 'confirm' && preview?.restoreAction ? { ...row, ...preview.restoreAction, presentation: row.presentation, capability: row.capability } : row);
  }
  function showPreview(announce = true) {
    deps.state.ui.mode = 'checkpointPreview';
    previewNavigation.reconcile(previewRows());
    if (preview && announce) deps.updateStatus(preview.summary);
  }
  function handleInput(code: string, key: string, ctrlKey = false) {
    if (deps.state.ui.mode === 'checkpointLabel') {
      if (!allowed('capture')) { reconcileAccess(); return; }
      fieldEditor.handle(code, key, ctrlKey);
      return;
    }
    if (waiting) {
      if (code === 'Escape') { reset(); open(); deps.cancel(); }
      return;
    }
    const mode = deps.state.ui.mode;
    const rows = mode === 'checkpointMenu' ? menuRows() : mode === 'checkpointList' ? listRows() : previewRows();
    navigation().reconcile(rows);
    if (code === 'Escape' && !rows.length) { open(); return; }
    const control = navigation().handle(code, key, rows, {
      label: (row) => row.label, tooltip: (row) => row.tooltip, updateStatus: deps.updateStatus, blip: deps.blip,
    });
    if (control.type === 'move') return;
    if (control.type === 'cancel') {
      if (mode === 'checkpointMenu') back();
      else if (mode === 'checkpointPreview') { showList(); }
      else open();
      deps.cancel();
      return;
    }
    if (control.type !== 'select') return;
    const row = rows[navigation().index];
    if (mode === 'checkpointMenu') {
      if (row.presentation === 'input') {
        const metadata = deps.state.session.checkpointUi?.labelField;
        if (!metadata || !allowed('capture')) { reconcileAccess(); return; }
        fieldEditor.open({ id: metadata.id, label: metadata.label, value: '', metadata: () => deps.state.session.checkpointUi?.labelField,
          active: () => allowed('capture'), submit: value => request(row.executor, 'capture', String(value)),
          submitted: () => { deps.state.ui.mode = 'checkpointMenu'; },
          cancel: () => { deps.state.ui.mode = 'checkpointMenu'; homeNavigation.reconcile(menuRows()); deps.announceMenuEntry(title('home'), menuRows()[homeNavigation.index]?.label ?? ''); return false; } });
      } else if (row.executor?.kind === 'interaction') request(row.executor, row.capability ?? 'view');
      else if (row.presentation !== 'empty') unsupported();
    } else if (mode === 'checkpointList') {
      if (row.executor?.kind === 'interaction') request(row.executor, row.capability ?? 'view');
      else if (row.presentation !== 'empty') unsupported();
    } else if (row.presentation === 'readout') {
      if (preview) deps.updateStatus(preview.summary);
    } else if (row.presentation === 'confirm' && preview && allowed('restore')) {
      const selected = preview;
      fieldEditor.delegate<void>({ active: () => allowed('restore') && preview === selected,
        open: (onConfirm, onCancel) => {
          const dialog: ConfirmationRequest = { prompt: selected.confirmationPrompt, options: rowsFor('confirm'), onConfirm, onCancel };
          restoreDialog = dialog; deps.openConfirmation(dialog);
          return () => { deps.closeConfirmation?.(dialog); if (restoreDialog === dialog) restoreDialog = null; };
        }, cancel: () => { restoreDialog = null; showPreview(); },
        select: () => {
          restoreDialog = null; deps.state.ui.mode = 'checkpointPreview';
          request(row.executor, 'restore');
        } });
    } else unsupported();
  }
  function unsupported(): void { deps.updateStatus('This checkpoint action needs a newer web app.'); deps.cancel(); }
  function result(message: Extract<IncomingMessage, { type: 'checkpoint_result' }>) {
    if (restoreCompletion && message.requestId === restoreCompletion && message.action === 'restore') {
      restoreCompletion = null;
      if (message.ok) { deps.updateStatus(message.message); deps.confirm(); }
      return;
    }
    if (!pending || message.requestId !== pending.requestId) return;
    progress.cancel();
    if (message.checkpointUi) deps.state.session.checkpointUi = message.checkpointUi;
    if (!allowed(pending.permission)) {
      reset(); reconcileAccess();
      if (!message.ok) { deps.updateStatus(message.message); deps.cancel(); }
      return;
    }
    pending = null;
    waiting = false;
    if (!message.ok) {
      if (message.action === 'capture' && fieldEditor.reject(message.message)) return;
      if (message.preview) { preview = message.preview; showPreview(false); }
      deps.updateStatus(message.message);
      deps.cancel();
      return;
    }
    if (message.action === 'list') {
      listNavigation.reset();
      checkpoints = message.checkpoints ?? [];
      pageOptions = rowsFor('list');
      showList();
    } else if (message.action === 'preview' && message.preview) {
      previewNavigation.reset();
      preview = message.preview;
      showPreview();
    } else {
      deps.state.ui.mode = message.action === 'restore' ? 'normal' : 'checkpointMenu';
      fieldEditor.accepted();
      homeNavigation.reconcile(menuRows());
      deps.updateStatus(message.message);
      deps.confirm();
    }
  }
  function reconcileAccess(): void {
    if (restoreDialog && !allowed('restore')) {
      fieldEditor.reset();
      restoreDialog = null;
      if (allowed('view')) showPreview(false);
    }
    if (pending && !allowed(pending.permission)) reset();
    const mode = deps.state.ui.mode;
    if ((mode === 'checkpointLabel' && !allowed('capture'))
      || ((mode === 'checkpointList' || mode === 'checkpointPreview') && !allowed('view'))) open(false);
    else if (mode === 'checkpointMenu' && !menuRows().length) { reset(); back(); }
    if (deps.state.ui.mode === 'checkpointMenu') homeNavigation.reconcile(menuRows());
  }
  return { open, reset, handleInput, result, reconcileAccess, getTextEntry: () => fieldEditor.getTextEntry(), getEditingMaxLength: () => fieldEditor.maxLength() };
}
