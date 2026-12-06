import type { CheckpointPreview, CheckpointSummary, IncomingMessage } from '../network/protocol';
import type { WorldBuilderDeps } from './worldBuilderController';
import { createMenuSession } from './menuSession';
import { getEditSessionAction } from './editSession';
import type { ConfirmationRequest } from './confirmationController';

type Row = { id: string; label: string; tooltip?: string };

/** Manual checkpoint capture, browsing, comparison and confirmed restore. */
export function createCheckpointController(deps: WorldBuilderDeps, back: () => void) {
  let page = 0;
  let listSelectedId: string | undefined;
  let checkpoints: CheckpointSummary[] = [];
  let hasNext = false;
  let preview: CheckpointPreview | null = null;
  let waiting = false;
  let sequence = 0;
  let pending: { action: 'capture' | 'list' | 'preview' | 'restore'; requestId: string } | null = null;
  let restoreCompletion: string | null = null;
  let restoreDialog: ConfirmationRequest | null = null;
  const rowsFor = (page: string): Row[] => deps.state.checkpointUi?.pages[page] ?? [];
  const title = (page: string): string => deps.state.checkpointUi?.titles[page] ?? '';
  const menu = createMenuSession<'home' | 'list' | 'preview', Row>({
    rows: page => page === 'home' ? menuRows() : page === 'list' ? listRows() : previewRows(),
    title, enter: () => {}, announce: deps.announceMenuEntry,
    status: deps.updateStatus, blip: deps.blip,
  });
  function allowed(action: 'capture' | 'list' | 'preview' | 'restore'): boolean {
    if (action === 'capture') return rowsFor('home').some(row => row.id === 'save');
    if (action === 'restore') return rowsFor('preview').some(row => row.id === 'restore');
    return rowsFor('preview').some(row => row.id === 'summary');
  }

  function reset(worldRestored = false) {
    if (restoreDialog) deps.closeConfirmation?.(restoreDialog);
    restoreDialog = null;
    restoreCompletion = worldRestored && pending?.action === 'restore' ? pending.requestId : null;
    pending = null;
    waiting = false;
    preview = null;
  }
  function request(packet: { action: 'capture' | 'list' | 'preview' | 'restore'; label?: string; page?: number; checkpointId?: string; worldRevision?: string }) {
    if (!allowed(packet.action)) { reconcileAccess(); return; }
    pending = { action: packet.action, requestId: `checkpoint-${++sequence}` };
    waiting = true;
    deps.send({ type: 'checkpoint_action', ...packet, requestId: pending.requestId });
  }

  const menuRows = () => rowsFor('home');
  function open() {
    reset();
    const rows = menuRows();
    if (!rows.length) { back(); return; }
    deps.state.mode = 'checkpointMenu';
    menu.open('home');
  }
  function label(checkpoint: CheckpointSummary): string {
    const time = new Intl.DateTimeFormat(undefined, { dateStyle: 'medium', timeStyle: 'long' }).format(checkpoint.createdAt);
    return `${checkpoint.displayLabel}, ${time}`;
  }
  function listRows(): Row[] {
    if (!allowed('list')) return [];
    const rows: Row[] = checkpoints.map((checkpoint) => ({ id: checkpoint.id, label: label(checkpoint), tooltip: checkpoint.tooltip }));
    for (const row of rowsFor('list')) {
      if ((row.id === 'previous' && page > 0) || (row.id === 'next' && hasNext) || (row.id === 'empty' && rows.length === 0)) rows.push(row);
    }
    return rows;
  }
  function showList() {
    deps.state.mode = 'checkpointList';
    menu.open('list', listSelectedId);
  }
  function requestList(nextPage: number) {
    listSelectedId = undefined;
    deps.state.mode = 'checkpointList';
    request({ action: 'list', page: nextPage });
  }
  function summary(value: CheckpointPreview): string {
    return value.summary;
  }
  function previewRows(): Row[] {
    return rowsFor('preview').map(row => row.id === 'summary' ? { ...row, tooltip: preview?.summary ?? row.tooltip } : row);
  }
  function showPreview() {
    deps.state.mode = 'checkpointPreview';
    menu.open('preview', undefined, { announce: false });
    if (preview) deps.updateStatus(summary(preview));
  }
  function handleInput(code: string, key: string, ctrlKey = false) {
    if (deps.state.mode === 'checkpointLabel') {
      const action = getEditSessionAction(code);
      if (action === 'cancel') { deps.setReplaceTextOnNextType(false); open(); return; }
      if (action === 'submit') {
        if (!allowed('capture')) { open(); return; }
        request({ action: 'capture', label: deps.state.nicknameInput.trim() });
        deps.setReplaceTextOnNextType(false);
        deps.state.mode = 'checkpointMenu';
      } else deps.applyTextInputEdit(code, key, deps.state.checkpointUi?.labelField.maxLength ?? 0, ctrlKey, true);
      return;
    }
    if (waiting) {
      if (code === 'Escape') { reset(); open(); deps.cancel(); }
      return;
    }
    const mode = deps.state.mode;
    const control = menu.handle(code, key);
    if (control.type === 'move') return;
    if (control.type === 'cancel') {
      if (mode === 'checkpointMenu') back();
      else if (mode === 'checkpointPreview') { showList(); }
      else open();
      deps.cancel();
      return;
    }
    if (control.type !== 'select') return;
    const row = menu.selected();
    if (!row) return;
    if (mode === 'checkpointMenu') {
      if (row.id === 'save') {
        deps.state.nicknameInput = '';
        deps.state.cursorPos = 0;
        deps.setReplaceTextOnNextType(true);
        deps.state.mode = 'checkpointLabel';
        deps.updateStatus(deps.state.checkpointUi?.labelField.tooltip ?? '');
      } else if (row.id === 'browse') requestList(0);
    } else if (mode === 'checkpointList') {
      if (row.id === 'previous' || row.id === 'next') { listSelectedId = undefined; requestList(page + (row.id === 'next' ? 1 : -1)); }
      else if (row.id === 'empty') return;
      else {
        listSelectedId = row.id;
        request({ action: 'preview', checkpointId: row.id });
      }
    } else if (row.id === 'summary') {
      if (preview) deps.updateStatus(summary(preview));
    } else if (row.id === 'restore' && preview && allowed('restore')) {
      const selected = preview;
      const dialog: ConfirmationRequest = {
        prompt: selected.confirmationPrompt,
        options: rowsFor('confirm'),
        onCancel: () => { if (restoreDialog !== dialog) return; restoreDialog = null; showPreview(); },
        onConfirm: () => {
          if (restoreDialog !== dialog) return;
          restoreDialog = null;
          if (!allowed('restore')) { open(); return; }
          deps.state.mode = 'checkpointPreview';
          request({ action: 'restore', checkpointId: selected.checkpoint.id, worldRevision: selected.worldRevision });
        },
      };
      restoreDialog = dialog;
      deps.openConfirmation(dialog);
    }
  }
  function result(message: Extract<IncomingMessage, { type: 'checkpoint_result' }>) {
    if (restoreCompletion && message.requestId === restoreCompletion && message.action === 'restore') {
      restoreCompletion = null;
      if (message.ok) { deps.updateStatus(message.message); deps.confirm(); }
      return;
    }
    if (!pending || message.requestId !== pending.requestId || message.action !== pending.action) return;
    if (message.checkpointUi) deps.state.checkpointUi = message.checkpointUi;
    if (!allowed(pending.action)) {
      reset(); reconcileAccess();
      if (!message.ok) { deps.updateStatus(message.message); deps.cancel(); }
      return;
    }
    pending = null;
    waiting = false;
    if (!message.ok) {
      if (message.preview) { preview = message.preview; showPreview(); }
      deps.updateStatus(message.message);
      deps.cancel();
      return;
    }
    if (message.action === 'list') {
      page = message.page ?? 0;
      checkpoints = message.checkpoints ?? [];
      hasNext = message.hasNext ?? false;
      showList();
    } else if (message.action === 'preview' && message.preview) {
      preview = message.preview;
      showPreview();
    } else {
      deps.state.mode = message.action === 'restore' ? 'normal' : 'checkpointMenu';
      menu.open('home', undefined, { announce: false });
      deps.updateStatus(message.message);
      deps.confirm();
    }
  }
  function reconcileAccess(): void {
    if (restoreDialog && !allowed('restore')) {
      deps.closeConfirmation?.(restoreDialog);
      restoreDialog = null;
      if (allowed('preview')) showPreview();
    }
    if (pending && !allowed(pending.action)) reset();
    const mode = deps.state.mode;
    if ((mode === 'checkpointLabel' && !allowed('capture'))
      || ((mode === 'checkpointList' || mode === 'checkpointPreview') && !allowed('preview'))) open();
    else if (mode === 'checkpointMenu' && !menuRows().length) { reset(); back(); }
    menu.take();
  }
  return { open, reset, handleInput, result, reconcileAccess };
}
