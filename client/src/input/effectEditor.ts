import type { IncomingMessage, OutgoingMessage } from '../network/protocol';
import type { EffectStage } from '../audio/effects';
import { handleMenuRowKey } from './listController';

type Request = Extract<OutgoingMessage, { type: 'effect_editor' }>;
type Result = Extract<IncomingMessage, { type: 'effect_editor_result' }>;
export type EffectTarget = Request['target'];

export function createEffectEditor(deps: {
  enter(): void; active(): boolean; send(packet: Request): void; status(text: string): void; blip(): void;
  updatePreview(chain: EffectStage[]): void;
  voice(): EffectStage[]; applyVoice(chain: EffectStage[], index?: number): void;
  preview(target: EffectTarget, id: string, chain: EffectStage[]): void; stopPreview(): void;
}) {
  let target: EffectTarget = 'voice';
  let id = '';
  let close = () => {};
  let result: Result | undefined;
  let index = 0;
  let pending = '';
  let seq = 0;

  function send(page: string, action = '') {
    pending = `effects-${++seq}`;
    deps.send({ type: 'effect_editor', target, targetId: id, page, action, revision: result?.revision ?? '',
      requestId: pending, ...(target === 'voice' ? { voice: deps.voice() } : {}) });
  }
  function reset() { deps.stopPreview(); pending = ''; result = undefined; index = 0; }
  return {
    reset,
    open(kind: EffectTarget, targetId: string, onClose: () => void) {
      reset(); target = kind; id = targetId; close = onClose; deps.enter(); send('chain');
    },
    receive(message: Result) {
      if (!deps.active() || message.requestId !== pending) return;
      pending = '';
      if (!message.ok) { reset(); close(); deps.status(message.message); return; }
      const last = result;
      result = message;
      index = last?.page === message.page ? Math.min(index, message.rows.length - 1) : 0;
      if (target === 'voice') deps.applyVoice(message.chain, /^\d+$/.test(message.page) ? Number(message.page) : undefined);
      deps.updatePreview(message.chain);
      const row = message.rows[index];
      deps.status([message.message, last?.page === message.page ? '' : message.title, row?.label].filter(Boolean).join(', '));
    },
    key(code: string, key: string, shift: boolean) {
      if (code === 'Escape') {
        if (pending || !result || result.page === 'chain') { reset(); close(); }
        else send('chain');
        return;
      }
      if (!result || pending) return;
      if (shift && code === 'Enter') { deps.preview(target, id, result.chain); return; }
      const row = result.rows[index];
      const operation = row && ({ ArrowLeft: row.left, ArrowRight: row.right, PageUp: row.pageUp, PageDown: row.pageDown } as Record<string, string | undefined>)[code];
      if (operation) { send(result.page, operation); return; }
      const control = handleMenuRowKey(code, key, result.rows, index, { label: r => r.label, tooltip: r => r.tooltip, updateStatus: deps.status, blip: deps.blip });
      if (control.type === 'move') index = control.index;
      else if (control.type === 'select' && row && !row.left) send(result.page, row.id);
    },
  };
}
