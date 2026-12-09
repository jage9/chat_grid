import type { IncomingMessage, OutgoingMessage } from '../network/protocol';
import { EFFECT_SEQUENCE, type EffectStage } from '../audio/effects';
import { createMenuCursor } from './menuCursor';
import { createAuthoringRequests } from './authoringRequests';
import { createFieldEditorSession } from './fieldEditorSession';
import { orderedMoveAction, orderedMoveShortcut, type CommandDescriptor } from './commandTypes';
import { announcePropertyAdjustment, announcePropertyValue, describePropertyHelp, propertyOperation } from './propertyControls';

type Request = Extract<OutgoingMessage, { type: 'effect_editor' }>;
type Result = Extract<IncomingMessage, { type: 'effect_editor_result' }>;
export type EffectTarget = Request['target'];
export type EffectEditorLease = (() => void) & { isActive: () => boolean };

export function createEffectEditor(deps: {
  enter(): void; active(): boolean; send(packet: Request): void; status(text: string): void; blip(): void; cancel(): void;
  updatePreview(chain: EffectStage[]): void;
  voice(): EffectStage[]; applyVoice(chain: EffectStage[], index?: number): void;
  quickActive?: () => boolean;
  voiceAdjusted?: (atDefault: boolean) => void;
  preview(target: EffectTarget, id: string, chain: EffectStage[]): void; stopPreview(): void;
  text?: {
    state: { nicknameInput: string; cursorPos: number };
    setReplaceTextOnNextType(value: boolean): void;
    applyTextInputEdit(code: string, key: string, maxLength: number, ctrlKey: boolean, allowReplace: boolean): void;
  };
}) {
  let target: EffectTarget = 'voice';
  let id = '';
  let close = () => {};
  let result: Result | undefined;
  const chainNavigation = createMenuCursor();
  const fieldNavigation = createMenuCursor();
  const navigation = () => result?.page === 'chain' ? chainNavigation : fieldNavigation;
  const requests = createAuthoringRequests<string>('effects');
  const pending = () => requests.pending?.requestId;
  let pendingAdjustment = false;
  let owner = 0;
  let editing = false;
  let retainedDraft: { page: string; effect: EffectStage['effect']; field: string; value: string } | undefined;
  let quickPending = false;
  const quickQueue: Array<{ stage: number; direction: 'next' | 'previous' }> = [];

  const fieldEditor = deps.text ? createFieldEditorSession({ state: deps.text.state, status: deps.status,
    cue: success => success ? deps.blip() : deps.cancel(), text: (code, key, limit, ctrlKey = false, replace = false) => deps.text!.applyTextInputEdit(code, key, limit, ctrlKey, replace),
    setReplace: deps.text.setReplaceTextOnNextType, enter: () => { editing = true; } }) : undefined;
  function send(page: string, action = '', adjustment = false, value?: number | string, revision = result?.revision ?? '') {
    const requestId = requests.begin('update', id, page);
    pendingAdjustment = adjustment;
    deps.send({ type: 'effect_editor', target, targetId: id, page, action, revision,
      requestId, ...(value === undefined ? {} : typeof value === 'string' ? { text: value } : { value }),
      ...(target === 'voice' ? { voice: deps.voice() } : {}) });
  }
  function reset() { owner += 1; deps.stopPreview(); requests.reset(); pendingAdjustment = false; result = undefined; chainNavigation.reset(); fieldNavigation.reset(); fieldEditor?.reset(); retainedDraft = undefined; editing = false; quickPending = false; quickQueue.length = 0; }
  function sendQuick() {
    const next = quickQueue.shift();
    if (!next) return;
    target = 'voice'; id = ''; quickPending = true;
    send(String(next.stage), next.direction === 'next' ? 'value:shortcutNext' : 'value:shortcutPrevious');
  }
  function sendQueuedStep(): void {
    while (!pending() && result && requests.hasSteps) {
      const step = requests.nextStep()!;
      const row = result.rows.find(row => `${result!.page}|${row.id}` === step.property);
      if (!row) { requests.discardProperty(step.property); continue; }
      const relative = propertyOperation(step.code, row);
      const action = relative && { previous: row.left, next: row.right, pageUp: row.pageUp, pageDown: row.pageDown }[relative];
      if (action) { send(result.page, action, true); return; }
    }
  }
  return {
    reset,
    adjustVoice(stage: number, direction: 'next' | 'previous') {
      if (!deps.voice()[stage] || !deps.quickActive?.() || (deps.active() && target !== 'voice')) return;
      quickQueue.push({ stage, direction });
      if (!quickPending && !pending()) sendQuick();
    },
    getContextCommands(): Array<CommandDescriptor & { run(): void }> {
      if (!result || pending() || editing) return [];
      navigation().reconcile(result.rows);
      const offered = result;
      return (offered.rows[navigation().index]?.contextActions ?? []).map(action => ({
        id: action.id, label: action.label, tooltip: action.tooltip, shortcut: action.id === 'preview' ? 'Shift+Enter' : orderedMoveShortcut(action.id), section: offered.title,
        run: () => {
          if (result !== offered || pending() || editing) return;
          if (action.id === 'preview') deps.preview(target, id, result.chain);
          else if (action.page && action.action) send(action.page, action.action);
        },
      }));
    },
    getTextEntry() {
      return editing ? fieldEditor?.getTextEntry() ?? null : null;
    },
    open(kind: EffectTarget, targetId: string, onClose: () => void) {
      reset(); target = kind; id = targetId; close = onClose; deps.enter(); send('chain');
      const opened = owner;
      return Object.assign(() => { if (opened === owner) reset(); }, { isActive: () => opened === owner && deps.active() });
    },
    receive(message: Result) {
      if (!requests.takeResult(message.requestId)) return;
      if (quickPending) {
        quickPending = false;
        if (!deps.quickActive?.()) { quickQueue.length = 0; return; }
        const value = message.rows.find(row => row.id === 'value')?.displayValue;
        const chainReview = message.page === 'chain' || !/^\d+$/.test(message.page) || value === undefined;
        if (!message.ok || chainReview) {
          quickQueue.length = 0;
          if (message.ok) deps.applyVoice(message.chain);
          deps.status(message.message || message.rows.map(row => row.label).join(', '));
          return;
        }
        const selected = Number(message.page);
        deps.applyVoice(message.chain, selected);
        const stage = message.chain[selected];
        if (stage) deps.voiceAdjusted?.(stage.value === EFFECT_SEQUENCE.find(preset => preset.id === stage.effect)?.defaultValue);
        if (message.message) deps.status(message.message);
        else announcePropertyValue(deps.status, value);
        sendQuick();
        return;
      }
      if (!deps.active()) return;
      const adjusted = pendingAdjustment;
      pendingAdjustment = false;
      const last = result;
      if (!message.ok) {
        requests.clearSteps();
        const currentField = message.rows.find(row => row.id === fieldEditor?.field);
        if (last?.page === message.page && currentField?.edit && message.revision && fieldEditor?.submitted) {
          result = message; navigation().reconcile(message.rows);
          if (fieldEditor.reject(message.message, message.revision, currentField.value)) return;
        }
        reset(); close(); deps.status(message.message); deps.cancel(); return;
      }
      const chainReview = Boolean(message.message) && message.page === 'chain';
      if (chainReview) {
        requests.clearSteps();
        const stage = last?.chain[Number(last.page)];
        const field = fieldEditor?.field;
        if (last && stage && field && fieldEditor?.submitted && deps.text) {
          retainedDraft = { page: last.page, effect: stage.effect, field, value: deps.text.state.nicknameInput };
        }
      }
      result = message;
      if (last?.page === message.page || message.page === 'chain') navigation().reconcile(message.rows);
      else navigation().open(message.rows);
      if (last?.page !== message.page) { editing = false; fieldEditor?.reset(); }

      if (target === 'voice') deps.applyVoice(message.chain, /^\d+$/.test(message.page) ? Number(message.page) : undefined);
      deps.updatePreview(message.chain);
      if (chainReview) { fieldEditor?.accepted(); deps.status(message.message); deps.cancel(); return; }
      const row = message.rows[navigation().index];
      if (adjusted && !message.message && last?.page === message.page && row?.displayValue !== undefined) {
        if (fieldEditor) fieldEditor.confirm(row.displayValue);
        else announcePropertyAdjustment({ updateStatus: deps.status, cue: () => deps.blip() }, row.displayValue);
      } else {
        fieldEditor?.accepted();
        deps.status([message.message, last?.page === message.page ? '' : message.title, row?.label].filter(Boolean).join(', '));
      }
      sendQueuedStep();
      if (!pending() && quickQueue.length) sendQuick();
    },
    key(code: string, key: string, shift: boolean, ctrlKey = false, altKey = false) {
      if (result) navigation().reconcile(result.rows);
      const selected = result?.rows[navigation().index];
      if (editing && fieldEditor) {
        if (code === 'Space' && selected) { deps.status(describePropertyHelp(selected.name ?? selected.label, selected, true)); return; }
        fieldEditor.handle(code, key, ctrlKey); return;
      }
      if (code === 'Escape') {
        if (pending() || !result || result.page === 'chain') { reset(); close(); }
        else send('chain');
        return;
      }
      if (!result) return;
      if (pending()) {
        const field = result.rows[navigation().index];
        if (field && propertyOperation(code, field)) requests.queueStep(`${result.page}|${field.id}`, code);
        return;
      }
      if (shift && code === 'Enter') { if (target !== 'elevator_stops') deps.preview(target, id, result.chain); return; }
      const row = result.rows[navigation().index];
      // An entry is any row the grid lets you remove; its moves are its up and down actions.
      const move = orderedMoveAction({ code, altKey }, row?.contextActions, Boolean(row?.contextActions?.some(a => a.id === 'remove')));
      if (move) {
        if (move === 'blocked') { deps.status('It cannot move further.'); deps.cancel(); }
        else if (move !== 'ignored' && move.page && move.action) send(move.page, move.action);
        return;
      }
      if (code === 'Enter' && row?.edit && fieldEditor) {
        const page = result.page, fieldId = row.id, opened = owner;
        const retry = retainedDraft?.page === page && retainedDraft.field === fieldId
          && retainedDraft.effect === result.chain[Number(page)]?.effect ? retainedDraft : undefined;
        if (retry) retainedDraft = undefined;
        fieldEditor.open({ id: fieldId, label: row.name ?? row.label, value: row.value ?? '', revision: result.revision,
          initialText: retry?.value,
          metadata: () => result?.page === page ? result.rows.find(field => field.id === fieldId) : undefined,
          active: () => opened === owner && deps.active() && result?.page === page,
          submit: (value, revision) => {
            const field = result?.rows.find(field => field.id === fieldId);
            if (pending() || !field?.edit || (typeof value !== 'number' && typeof value !== 'string')) return false;
            send(page, field.edit, true, value, revision); return true;
          }, submitted: () => { editing = false; },
          cancel: () => { editing = false; deps.status(result?.rows.find(field => field.id === fieldId)?.label ?? 'This effect field is no longer available.'); return false; } });
        return;
      }
      const relative = propertyOperation(code, row);
      const operation = row && relative && { previous: row.left, next: row.right, pageUp: row.pageUp, pageDown: row.pageDown }[relative];
      if (operation) { send(result.page, operation, true); return; }
      const control = navigation().handle(code, key, result.rows, {
        label: r => r.label,
        tooltip: r => r.valueType ? describePropertyHelp(r.name ?? r.label, r, true) : r.tooltip,
        updateStatus: deps.status, blip: deps.blip,
      });
      if (control.type === 'move') return;
      else if (control.type === 'select' && row && !row.left) send(result.page, row.id);
    },
  };
}
