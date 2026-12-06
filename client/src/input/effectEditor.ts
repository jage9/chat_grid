import type { IncomingMessage, OutgoingMessage } from '../network/protocol';
import { EFFECT_SEQUENCE, type EffectStage } from '../audio/effects';
import { handleMenuRowKey } from './listController';
import type { CommandDescriptor } from './commandTypes';
import { announcePropertyAdjustment, announcePropertyValue, applyNumericPropertyKey, describePropertyHelp, propertyOperation, validateNumericPropertyInput } from './propertyControls';

type Request = Extract<OutgoingMessage, { type: 'effect_editor' }>;
type Result = Extract<IncomingMessage, { type: 'effect_editor_result' }>;
export type EffectTarget = Request['target'];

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
  let index = 0;
  let chainIndex = 0;
  let pending = '';
  let pendingAdjustment = false;
  let seq = 0;
  let owner = 0;
  let editing = false;
  let quickPending = false;
  const quickQueue: Array<{ stage: number; direction: 'next' | 'previous' }> = [];

  function send(page: string, action = '', adjustment = false, value?: number) {
    pending = `effects-${++seq}`;
    pendingAdjustment = adjustment;
    deps.send({ type: 'effect_editor', target, targetId: id, page, action, revision: result?.revision ?? '',
      requestId: pending, ...(value === undefined ? {} : { value }), ...(target === 'voice' ? { voice: deps.voice() } : {}) });
  }
  function reset() { owner += 1; deps.stopPreview(); pending = ''; pendingAdjustment = false; result = undefined; index = 0; chainIndex = 0; editing = false; quickPending = false; quickQueue.length = 0; }
  function sendQuick() {
    const next = quickQueue.shift();
    if (!next) return;
    target = 'voice'; id = ''; quickPending = true;
    send(String(next.stage), next.direction === 'next' ? 'value:shortcutNext' : 'value:shortcutPrevious');
  }
  return {
    reset,
    adjustVoice(stage: number, direction: 'next' | 'previous') {
      if (!deps.voice()[stage] || !deps.quickActive?.()) return;
      quickQueue.push({ stage, direction });
      if (!quickPending) sendQuick();
    },
    getContextCommands(): Array<CommandDescriptor & { run(): void }> {
      if (!result || pending || editing) return [];
      const offered = result;
      return (offered.rows[index]?.contextActions ?? []).map(action => ({
        id: action.id, label: action.label, tooltip: action.tooltip, shortcut: action.id === 'preview' ? 'Shift+Enter' : '', section: 'Effects',
        run: () => {
          if (result !== offered || pending || editing) return;
          if (action.id === 'preview') deps.preview(target, id, result.chain);
          else if (action.page && action.action) send(action.page, action.action);
        },
      }));
    },
    getTextEntry() {
      const row = result?.rows[index];
      return editing && row && deps.text ? { label: row.name ?? row.label, value: deps.text.state.nicknameInput, maxLength: 20, inputMode: 'decimal' as const, submitLabel: 'Save' } : null;
    },
    open(kind: EffectTarget, targetId: string, onClose: () => void) {
      reset(); target = kind; id = targetId; close = onClose; deps.enter(); send('chain');
      const opened = owner;
      return () => { if (opened === owner) reset(); };
    },
    receive(message: Result) {
      if (message.requestId !== pending) return;
      if (quickPending) {
        quickPending = false; pending = '';
        if (!deps.quickActive?.()) { quickQueue.length = 0; return; }
        if (message.ok) {
          const selected = Number(message.page);
          deps.applyVoice(message.chain, selected);
          const stage = message.chain[selected];
          if (stage) deps.voiceAdjusted?.(stage.value === EFFECT_SEQUENCE.find(preset => preset.id === stage.effect)?.defaultValue);
          const value = message.rows.find(row => row.id === 'value')?.displayValue;
          if (message.message) deps.status(message.message);
          else if (value !== undefined) announcePropertyValue(deps.status, value);
        } else deps.status(message.message);
        sendQuick();
        return;
      }
      if (!deps.active()) return;
      const adjusted = pendingAdjustment;
      pending = '';
      pendingAdjustment = false;
      if (!message.ok) { reset(); close(); deps.status(message.message); deps.cancel(); return; }
      const last = result;
      result = message;
      index = Math.max(0, Math.min(last?.page === message.page ? index : message.page === 'chain' ? chainIndex : 0, message.rows.length - 1));
      if (/^\d+$/.test(message.page)) chainIndex = Number(message.page);
      if (target === 'voice') deps.applyVoice(message.chain, /^\d+$/.test(message.page) ? Number(message.page) : undefined);
      deps.updatePreview(message.chain);
      const row = message.rows[index];
      if (adjusted && !message.message && last?.page === message.page && row?.displayValue !== undefined) {
        announcePropertyAdjustment({ updateStatus: deps.status, cue: () => deps.blip() }, row.displayValue);
      } else {
        deps.status([message.message, last?.page === message.page ? '' : message.title, row?.label].filter(Boolean).join(', '));
      }
    },
    key(code: string, key: string, shift: boolean, ctrlKey = false) {
      const selected = result?.rows[index];
      if (editing && deps.text && result && selected) {
        if (code === 'Escape') { editing = false; deps.status(selected.label); return; }
        if (code === 'Enter') {
          const parsed = validateNumericPropertyInput(selected.name ?? selected.label, deps.text.state.nicknameInput, selected, false);
          if (!parsed.ok) { deps.status(parsed.message); return; }
          editing = false;
          send(result.page, selected.edit, true, parsed.value);
          return;
        }
        if (code === 'Space') { deps.status(describePropertyHelp(selected.name ?? selected.label, selected, true)); return; }
        if (applyNumericPropertyKey(code, deps.text.state, selected, {
          setReplaceTextOnNextType: deps.text.setReplaceTextOnNextType, updateStatus: deps.status, cue: success => success ? deps.blip() : deps.cancel(),
        }, selected.value)) return;
        deps.text.applyTextInputEdit(code, key, 20, ctrlKey, true);
        return;
      }
      if (code === 'Escape') {
        if (pending || !result || result.page === 'chain') { reset(); close(); }
        else send('chain');
        return;
      }
      if (!result || pending) return;
      if (shift && code === 'Enter') { deps.preview(target, id, result.chain); return; }
      const row = result.rows[index];
      if (code === 'Enter' && row?.edit && deps.text) {
        editing = true;
        deps.text.state.nicknameInput = String(row.value ?? '');
        deps.text.state.cursorPos = deps.text.state.nicknameInput.length;
        deps.text.setReplaceTextOnNextType(true);
        deps.status(`Edit ${row.name ?? row.label}, ${row.displayValue}`);
        return;
      }
      const relative = propertyOperation(code, row);
      const operation = row && relative && { previous: row.left, next: row.right, pageUp: row.pageUp, pageDown: row.pageDown }[relative];
      if (operation) { send(result.page, operation, true); return; }
      const control = handleMenuRowKey(code, key, result.rows, index, {
        label: r => r.label,
        tooltip: r => r.valueType ? describePropertyHelp(r.name ?? r.label, r, true) : r.tooltip,
        updateStatus: deps.status, blip: deps.blip,
      });
      if (control.type === 'move') { index = control.index; if (result.page === 'chain') chainIndex = index; }
      else if (control.type === 'select' && row && !row.left) send(result.page, row.id);
    },
  };
}
