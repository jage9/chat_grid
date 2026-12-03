import type { CheckpointPreview, CheckpointSummary, IncomingMessage } from '../network/protocol';
import type { WorldBuilderDeps } from './worldBuilderController';
import { handleMenuRowKey } from './listController';
import { getEditSessionAction } from './editSession';

type Row = { id: string; label: string; tooltip?: string };

/** Manual checkpoint capture, browsing, comparison and confirmed restore. */
export function createCheckpointController(deps: WorldBuilderDeps, back: () => void) {
  let index = 0;
  let page = 0;
  let listIndex = 0;
  let checkpoints: CheckpointSummary[] = [];
  let navigationRows: Row[] = [];
  let preview: CheckpointPreview | null = null;
  let waiting = false;
  let sequence = 0;
  let pending: { action: 'capture' | 'list' | 'preview' | 'restore'; requestId: string } | null = null;
  let restoreCompletion: string | null = null;

  function reset(worldRestored = false) {
    restoreCompletion = worldRestored && pending?.action === 'restore' ? pending.requestId : null;
    pending = null;
    waiting = false;
    preview = null;
  }
  function request(packet: { action: 'capture' | 'list' | 'preview' | 'restore'; label?: string; page?: number; checkpointId?: string; worldRevision?: string }) {
    pending = { action: packet.action, requestId: `checkpoint-${++sequence}` };
    waiting = true;
    deps.send({ type: 'checkpoint_action', ...packet, requestId: pending.requestId });
  }

  const allowed = (action: string) => deps.state.checkpointUi?.allowedActions.includes(action) ?? false;
  const menuRows = (): Row[] => deps.state.checkpointUi?.homeRows ?? [];
  function open() {
    reset();
    index = 0;
    const rows = menuRows();
    if (!rows.length) { back(); return; }
    deps.state.mode = 'checkpointMenu';
    deps.announceMenuEntry(deps.state.checkpointUi!.title, rows[0].label);
  }
  function label(checkpoint: CheckpointSummary): string {
    const time = new Intl.DateTimeFormat(undefined, { dateStyle: 'medium', timeStyle: 'long' }).format(checkpoint.createdAt);
    return `${checkpoint.displayName}, ${time}, ${checkpoint.countsText}`;
  }
  function listRows(): Row[] {
    if (!allowed('list')) return [];
    const rows: Row[] = checkpoints.map((checkpoint) => ({ id: checkpoint.id, label: label(checkpoint), tooltip: checkpoint.tooltip }));
    rows.push(...navigationRows);
    return rows;
  }
  function showList() {
    deps.state.mode = 'checkpointList';
    const rows = listRows();
    index = Math.min(index, Math.max(0, rows.length - 1));
    deps.announceMenuEntry(deps.state.checkpointUi!.listTitle, rows[index]?.label ?? '');
  }
  function requestList(nextPage: number) {
    index = 0;
    deps.state.mode = 'checkpointList';
    request({ action: 'list', page: nextPage });
  }
  function summary(value: CheckpointPreview): string {
    return `${label(value.checkpoint)}. ${value.summary}`;
  }
  function previewRows(): Row[] {
    if (!allowed('preview')) return [];
    return (preview?.rows ?? []).filter(row => row.id !== 'restore' || allowed('restore')).map(row => row.id === 'summary' ? { ...row, tooltip: summary(preview!) } : row);
  }
  function showPreview() {
    deps.state.mode = 'checkpointPreview';
    index = 0;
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
      } else if (deps.state.checkpointUi) deps.applyTextInputEdit(code, key, deps.state.checkpointUi.labelField.maxLength, ctrlKey, true);
      return;
    }
    if (waiting) {
      if (code === 'Escape') { reset(); open(); deps.cancel(); }
      return;
    }
    const mode = deps.state.mode;
    const rows = mode === 'checkpointMenu' ? menuRows() : mode === 'checkpointList' ? listRows() : previewRows();
    index = Math.min(index, Math.max(0, rows.length - 1));
    if (code === 'Escape' && !rows.length) { open(); return; }
    const control = handleMenuRowKey(code, key, rows, index, {
      label: (row) => row.label, tooltip: (row) => row.tooltip, updateStatus: deps.updateStatus, blip: deps.blip,
    });
    if (control.type === 'move') { index = control.index; return; }
    if (control.type === 'cancel') {
      if (mode === 'checkpointMenu') back();
      else if (mode === 'checkpointPreview') { index = listIndex; showList(); }
      else open();
      deps.cancel();
      return;
    }
    if (control.type !== 'select') return;
    const row = rows[index];
    if (mode === 'checkpointMenu') {
      if (row.id === 'save') {
        deps.state.nicknameInput = '';
        deps.state.cursorPos = 0;
        deps.setReplaceTextOnNextType(true);
        deps.state.mode = 'checkpointLabel';
        deps.updateStatus(deps.state.checkpointUi!.labelField.prompt);
      } else requestList(0);
    } else if (mode === 'checkpointList') {
      if (row.id === 'previous' || row.id === 'next') { index = 0; requestList(page + (row.id === 'next' ? 1 : -1)); }
      else if (row.id === 'empty') return;
      else {
        listIndex = index;
        request({ action: 'preview', checkpointId: row.id });
      }
    } else if (row.id === 'summary') {
      if (preview) deps.updateStatus(summary(preview));
    } else if (preview && allowed('restore')) {
      const selected = preview;
      deps.openOptionSelector({
        title: `${selected.confirmationPrompt} ${summary(selected)}`,
        options: selected.confirmationRows,
        onCancel: showPreview,
        onSelect: (id) => {
          if (id !== 'yes') { showPreview(); return; }
          if (!allowed('restore')) { open(); return; }
          deps.state.mode = 'checkpointPreview';
          request({ action: 'restore', checkpointId: selected.checkpoint.id, worldRevision: selected.worldRevision });
        },
      });
    }
  }
  function result(message: Extract<IncomingMessage, { type: 'checkpoint_result' }>) {
    if (restoreCompletion && message.requestId === restoreCompletion && message.action === 'restore') {
      restoreCompletion = null;
      if (message.ok) { deps.updateStatus(message.message); deps.confirm(); }
      return;
    }
    if (!pending || message.requestId !== pending.requestId || message.action !== pending.action) return;
    pending = null;
    waiting = false;
    if (message.ui) deps.state.checkpointUi = message.ui;
    if (!message.ok) {
      if (message.preview) { preview = message.preview; showPreview(); }
      deps.updateStatus(message.message);
      deps.cancel();
      return;
    }
    if (message.action === 'list') {
      page = message.page ?? 0;
      checkpoints = message.checkpoints ?? [];
      navigationRows = message.navigationRows ?? [];
      showList();
    } else if (message.action === 'preview' && message.preview) {
      preview = message.preview;
      showPreview();
    } else {
      deps.state.mode = message.action === 'restore' ? 'normal' : 'checkpointMenu';
      index = 0;
      deps.updateStatus(message.message);
      deps.confirm();
    }
  }
  return { open, reset, handleInput, result };
}
