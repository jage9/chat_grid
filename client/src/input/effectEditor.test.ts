import { expect, it, vi } from 'vitest';
import { createEffectEditor } from './effectEditor';
import { incomingMessageSchema, type OutgoingMessage } from '../network/protocol';
import { applyTextInput, mapTextInputKey, shouldReplaceCurrentText } from './textInput';

it('keeps the exterior effect target through the shared preview path', () => {
  const send = vi.fn(), preview = vi.fn();
  const editor = createEffectEditor({ enter: vi.fn(), active: () => true, send, status: vi.fn(), blip: vi.fn(), cancel: vi.fn(),
    voice: () => [], applyVoice: vi.fn(), updatePreview: vi.fn(), preview, stopPreview: vi.fn() });
  editor.open('elevator_outside', 'car', vi.fn());
  expect(send.mock.lastCall![0]).toMatchObject({ target: 'elevator_outside', targetId: 'car' });
  editor.receive({ type: 'effect_editor_result', requestId: send.mock.lastCall![0].requestId, ok: true, message: '',
    title: 'Effects', revision: 'outside-1', page: 'chain', rows: [], chain: [] });
  editor.key('Enter', 'Enter', true);
  expect(preview).toHaveBeenCalledExactlyOnceWith('elevator_outside', 'car', []);
});

function interaction() {
  const state = { nicknameInput: '', cursorPos: 0 }, status = vi.fn(), blip = vi.fn(), cancel = vi.fn(), close = vi.fn();
  const send = vi.fn<(p: Extract<OutgoingMessage, { type: 'effect_editor' }>) => void>();
  let replace = false;
  const editor = createEffectEditor({ enter: vi.fn(), active: () => true, send, status, blip, cancel,
    voice: () => [], applyVoice: vi.fn(), updatePreview: vi.fn(), preview: vi.fn(), stopPreview: vi.fn(),
    text: { state, setReplaceTextOnNextType: value => { replace = value; }, applyTextInputEdit: (code, key, maxLength) => {
      const decision = shouldReplaceCurrentText(code, key, replace); replace = decision.replaceTextOnNextType;
      const input = decision.shouldReplace ? { newString: key, newCursorPos: key.length } : applyTextInput(mapTextInputKey(code, key), state.nicknameInput, state.cursorPos, maxLength);
      state.nicknameInput = input.newString; state.cursorPos = input.newCursorPos;
    } } });
  const row = { id: 'value', name: 'Amount', label: 'Amount, 0.2', tooltip: 'Change the amount.', valueType: 'number', value: 0.2,
    displayValue: '0.2', edit: 'value:set', right: 'value:next', left: 'value:previous', range: { min: -1, max: 1, step: 0.01 } };
  function reply(rows: unknown[] = [row], revision = '1', page = '0', ok = true, message = '') {
    const result = incomingMessageSchema.parse({ type: 'effect_editor_result', requestId: send.mock.lastCall![0].requestId,
      page, rows, revision, chain: [{ effect: 'delay', value: 0.2, amount: 0.1, bypass: false }], ok, title: 'Effects', message });
    if (result.type !== 'effect_editor_result') throw new Error('Unexpected response');
    editor.receive(result); return result;
  }
  editor.open('item', 'speaker', close); const initial = reply();
  return { editor, row, reply, initial, state, status, blip, cancel, close, send,
    key: (code: string, key = code) => editor.key(code, key, false), type: (value: string) => { for (const key of value) editor.key('', key, false); } };
}

it('retains a draft only when rejection returns the same authoritative effect field', () => {
  const t = interaction(); t.key('Enter'); t.type('-0.35');
  expect(t.editor.getTextEntry()).toMatchObject({ inputMode: 'text', maxLength: 64, value: '-0.35' });
  t.key('Enter'); t.status.mockClear();
  t.reply([{ ...t.row, value: 0.5, displayValue: '0.5' }], '2', '0', false, 'Effects changed. Review and retry.');
  expect(t.editor.getTextEntry()?.value).toBe('-0.35');
  expect(t.status).toHaveBeenCalledExactlyOnceWith('Effects changed. Review and retry.');
  t.key('Enter'); expect(t.send.mock.lastCall![0]).toMatchObject({ action: 'value:set', value: -0.35, revision: '2' });
  t.status.mockClear(); t.reply([{ ...t.row, value: -0.35, displayValue: '-0.35' }], '3');
  expect(t.status.mock.calls).toEqual([['-0.35']]); expect(t.blip).toHaveBeenCalledOnce();
});

it('retains the draft for explicit effect review and discards queued positional edits', () => {
  const t = interaction(); t.key('Enter'); t.type('0.35'); t.key('Enter'); t.key('ArrowRight'); t.key('ArrowRight');
  const count = t.send.mock.calls.length;
  t.status.mockClear();
  t.reply([{ id: 'open:0', label: 'Current delay stage', tooltip: 'Review this stage.' }], '2', 'chain', true, 'Effects changed. Review and retry.');
  expect(t.editor.getTextEntry()).toBeNull(); expect(t.state.nicknameInput).toBe('0.35');
  expect(t.status).toHaveBeenCalledExactlyOnceWith('Effects changed. Review and retry.');
  expect(t.blip).not.toHaveBeenCalled(); expect(t.send).toHaveBeenCalledTimes(count);
  t.state.nicknameInput = 'other prompt';
  t.key('Enter');
  expect(t.send.mock.lastCall![0]).toMatchObject({ action: 'open:0', revision: '2' });
  t.reply([{ ...t.row, value: 0.5, displayValue: '0.5' }], '3');
  t.key('Enter');
  expect(t.editor.getTextEntry()?.value).toBe('0.35');
  t.key('Enter');
  expect(t.send.mock.lastCall![0]).toMatchObject({ action: 'value:set', value: 0.35, revision: '3' });
});

it('serializes held effect adjustments against each accepted projection', () => {
  const t = interaction(); t.status.mockClear(); t.key('ArrowRight'); t.key('ArrowRight'); t.key('ArrowRight');
  expect(t.send).toHaveBeenCalledTimes(2);
  t.reply([{ ...t.row, value: 0.21, displayValue: '0.21' }], '2');
  expect(t.send.mock.lastCall![0]).toMatchObject({ action: 'value:next', revision: '2' });
  t.reply([{ ...t.row, value: 0.22, displayValue: '0.22' }], '3');
  t.reply([{ ...t.row, value: 0.23, displayValue: '0.23' }], '4');
  expect(t.status.mock.calls).toEqual([['0.21'], ['0.22'], ['0.23']]); expect(t.blip).toHaveBeenCalledTimes(3);
});

it('uses live effect constraints and retires a field removed during text entry', () => {
  const t = interaction(); t.key('Enter'); t.initial.rows[0].range!.max = 0.1; t.type('0.2'); t.key('Enter');
  expect(t.status).toHaveBeenLastCalledWith('Amount must be between -1 and 0.1.'); expect(t.send).toHaveBeenCalledOnce();
  t.initial.rows.splice(0); t.key('Enter');
  expect(t.editor.getTextEntry()).toBeNull(); expect(t.status).toHaveBeenLastCalledWith('This property is no longer editable.');
  expect(t.send).toHaveBeenCalledOnce();
});

it('closes a denied effect editor and ignores later input without applying queued steps', () => {
  const t = interaction(); t.key('Enter'); t.type('0.3'); t.key('Enter'); t.key('ArrowRight');
  t.reply([], '', 'chain', false, 'This item is no longer editable.');
  expect(t.close).toHaveBeenCalledOnce(); expect(t.editor.getTextEntry()).toBeNull(); expect(t.blip).not.toHaveBeenCalled();
  const sent = t.send.mock.calls.length; t.key('Enter'); expect(t.send).toHaveBeenCalledTimes(sent);
});

it('drops queued positional voice shortcuts after an external chain review response', () => {
  const send = vi.fn<(packet: Extract<OutgoingMessage, { type: 'effect_editor' }>) => void>(), status = vi.fn(), adjusted = vi.fn();
  let voice = [{ effect: 'delay' as const, value: 1, amount: 0.1, bypass: false }];
  const editor = createEffectEditor({ enter: vi.fn(), active: () => false, quickActive: () => true, send, status,
    blip: vi.fn(), cancel: vi.fn(), voice: () => voice, applyVoice: chain => { voice = chain as typeof voice; },
    voiceAdjusted: adjusted, updatePreview: vi.fn(), preview: vi.fn(), stopPreview: vi.fn() });
  editor.adjustVoice(0, 'next'); editor.adjustVoice(0, 'next');
  const replacement = [{ effect: 'delay' as const, value: 20, amount: 0.3, bypass: false }];
  const reply = incomingMessageSchema.parse({ type: 'effect_editor_result', requestId: send.mock.lastCall![0].requestId,
    page: 'chain', rows: [{ id: 'open:0', label: 'Replacement stage', tooltip: '' }], revision: 'changed', chain: replacement,
    ok: true, title: 'Effects', message: 'Effects changed. Review and retry.' });
  if (reply.type !== 'effect_editor_result') throw new Error('Unexpected response');
  editor.receive(reply);
  expect(send).toHaveBeenCalledOnce(); expect(voice).toEqual(replacement); expect(adjusted).not.toHaveBeenCalled();
  expect(status).toHaveBeenLastCalledWith('Effects changed. Review and retry.');
  editor.adjustVoice(0, 'previous');
  expect(send.mock.lastCall![0]).toMatchObject({ action: 'value:shortcutPrevious', voice: replacement });
  expect(send).toHaveBeenCalledTimes(2);
});

it('drives live controls from the grid, previews only on request and ignores late replies', () => {
  const send = vi.fn<(p: Extract<OutgoingMessage, { type: 'effect_editor' }>) => void>();
  const preview = vi.fn(), stopPreview = vi.fn(), status = vi.fn(), close = vi.fn(), blip = vi.fn();
  const editor = createEffectEditor({ enter: vi.fn(), active: () => true, send, status, blip, cancel: vi.fn(),
    voice: () => [], applyVoice: vi.fn(), updatePreview: vi.fn(), preview, stopPreview });
  editor.open('item', 'speaker', close);
  const receive = (page: string, rows: unknown[], revision: string) => {
    const packet = incomingMessageSchema.parse({ type: 'effect_editor_result', requestId: send.mock.lastCall![0].requestId,
      page, rows, revision, chain: [], ok: true, title: 'Effects', message: '' });
    if (packet.type === 'effect_editor_result') editor.receive(packet);
  };
  receive('chain', [{ id: 'open:0', label: '1. Delay, Base delay, 20 milliseconds, Delay per square, 0 milliseconds per square', tooltip: 'Open this effect.' }], '1');
  expect(status).toHaveBeenLastCalledWith('Effects, 1. Delay, Base delay, 20 milliseconds, Delay per square, 0 milliseconds per square');
  editor.key('Enter', '', false);
  expect(send.mock.lastCall![0]).toMatchObject({ action: 'open:0', targetId: 'speaker', revision: '1' });
  receive('0', [{ id: 'value', label: 'Base delay, 20 milliseconds', tooltip: 'Adjust the delay.', valueType: 'number', displayValue: '20 milliseconds', right: 'value:next', pageUp: 'value:pageUp', pageDown: 'value:pageDown' }], '1');
  editor.key('Space', '', false);
  expect(status).toHaveBeenLastCalledWith('Adjust the delay. Type: number. Editable.');
  editor.key('ArrowRight', '', false);
  expect(send.mock.lastCall![0]).toMatchObject({ action: 'value:next', page: '0', revision: '1' });
  expect(status).toHaveBeenLastCalledWith('Adjust the delay. Type: number. Editable.');
  expect(blip).not.toHaveBeenCalled();
  receive('0', [{ id: 'value', label: 'Base delay, 20.01 milliseconds', tooltip: '', valueType: 'number', displayValue: '20.01 milliseconds', pageUp: 'value:pageUp', pageDown: 'value:pageDown' }], '2');
  expect(status).toHaveBeenLastCalledWith('20.01 milliseconds');
  expect(blip).toHaveBeenCalledOnce();
  const feedbackCount = status.mock.calls.length;
  receive('0', [{ id: 'value', label: 'Base delay, 20.01 milliseconds', tooltip: '', valueType: 'number', displayValue: '20.01 milliseconds' }], '2');
  expect(status).toHaveBeenCalledTimes(feedbackCount);
  expect(blip).toHaveBeenCalledOnce();
  editor.key('PageUp', '', false);
  expect(send.mock.lastCall![0]).toMatchObject({ action: 'value:pageUp', revision: '2' });
  expect(status).toHaveBeenCalledTimes(feedbackCount);
  receive('0', [{ id: 'value', label: 'Base delay, 20.11 milliseconds', tooltip: '', valueType: 'number', displayValue: '20.11 milliseconds', pageDown: 'value:pageDown' }], '3');
  expect(status.mock.calls.slice(feedbackCount)).toEqual([['20.11 milliseconds']]);
  expect(blip).toHaveBeenCalledTimes(2);
  editor.key('PageDown', '', false);
  expect(send.mock.lastCall![0]).toMatchObject({ action: 'value:pageDown', revision: '3' });
  receive('0', [{ id: 'value', label: 'Base delay, 20.01 milliseconds', tooltip: '', valueType: 'number', displayValue: '20.01 milliseconds' }], '4');
  expect(status).toHaveBeenLastCalledWith('20.01 milliseconds');
  expect(blip).toHaveBeenCalledTimes(3);
  expect(preview).not.toHaveBeenCalled();
  editor.key('Enter', '', true);
  expect(preview).toHaveBeenCalledWith('item', 'speaker', []);
  editor.key('Escape', '', false);
  editor.key('Escape', '', false);
  expect(close).toHaveBeenCalledOnce();
  const count = status.mock.calls.length;
  receive('chain', [], '3');
  expect(status).toHaveBeenCalledTimes(count);
  expect(blip).toHaveBeenCalledTimes(3);
});

it('does not give an adjustment cue for a rejected or duplicate reply', () => {
  const send = vi.fn<(p: Extract<OutgoingMessage, { type: 'effect_editor' }>) => void>();
  const status = vi.fn(), blip = vi.fn(), close = vi.fn(), cancel = vi.fn();
  const editor = createEffectEditor({ enter: vi.fn(), active: () => true, send, status, blip, cancel,
    voice: () => [], applyVoice: vi.fn(), updatePreview: vi.fn(), preview: vi.fn(), stopPreview: vi.fn() });
  editor.open('item', 'speaker', close);
  const row = { id: 'value', label: 'Amount, 50 percent', valueType: 'number', displayValue: '50 percent', right: 'value:next', tooltip: '' };
  const initial = incomingMessageSchema.parse({ type: 'effect_editor_result', requestId: send.mock.lastCall![0].requestId,
    page: '0', rows: [row], revision: '1', chain: [], ok: true, title: 'Reverb', message: '' });
  if (initial.type !== 'effect_editor_result') throw new Error('Unexpected packet');
  editor.receive(initial);
  editor.key('ArrowRight', '', false);
  const denied = { ...initial, requestId: send.mock.lastCall![0].requestId, ok: false, message: 'This item changed. Open its properties again.' };
  editor.receive(denied);
  editor.receive(denied);
  expect(status.mock.calls).toEqual([['Reverb, Amount, 50 percent'], ['This item changed. Open its properties again.']]);
  expect(close).toHaveBeenCalledOnce();
  expect(blip).not.toHaveBeenCalled();
  expect(cancel).toHaveBeenCalledOnce();
});

it('uses the shared numeric text entry and submits the precise value without optimistic feedback', () => {
  const send = vi.fn<(p: Extract<OutgoingMessage, { type: 'effect_editor' }>) => void>();
  const status = vi.fn(), state = { nicknameInput: '', cursorPos: 0 }, editText = vi.fn(), blip = vi.fn(), cancel = vi.fn();
  const editor = createEffectEditor({ enter: vi.fn(), active: () => true, send, status, blip, cancel,
    voice: () => [], applyVoice: vi.fn(), updatePreview: vi.fn(), preview: vi.fn(), stopPreview: vi.fn(),
    text: { state, setReplaceTextOnNextType: vi.fn(), applyTextInputEdit: editText } });
  editor.open('item', 'speaker', vi.fn());
  const row = { id: 'value', name: 'Base delay (ms)', label: 'Base delay, 20 milliseconds', valueType: 'number', value: 20,
    displayValue: '20 milliseconds', edit: 'value:set', tooltip: 'Delay in milliseconds.', range: { min: 0, max: 1000, step: 0.01 } };
  const receive = (displayValue: string) => {
    const packet = incomingMessageSchema.parse({ type: 'effect_editor_result', requestId: send.mock.lastCall![0].requestId,
      page: '0', rows: [{ ...row, displayValue }], revision: '1', chain: [], ok: true, title: 'Delay', message: '' });
    if (packet.type === 'effect_editor_result') editor.receive(packet);
  };
  receive('20 milliseconds');
  editor.key('Enter', '', false);
  expect(editor.getTextEntry()).toMatchObject({ label: 'Base delay (ms)', value: '20', inputMode: 'decimal' });
  editor.key('KeyA', 'a', false, true);
  expect(editText).toHaveBeenCalledWith('KeyA', 'a', 64, true, true);
  state.nicknameInput = '1000';
  editor.key('ArrowUp', '', false);
  expect(state.nicknameInput).toBe('1000');
  expect(cancel).toHaveBeenCalledOnce();
  expect(blip).not.toHaveBeenCalled();
  state.nicknameInput = '0.01';
  editor.key('Enter', '', false);
  expect(send.mock.lastCall![0]).toMatchObject({ action: 'value:set', value: 0.01, revision: '1' });
  const count = status.mock.calls.length;
  receive('0.01 milliseconds');
  expect(status.mock.calls.slice(count)).toEqual([['0.01 milliseconds']]);
  expect(blip).toHaveBeenCalledOnce();
  expect(editor.getTextEntry()).toBeNull();
});

it('returns to the selected chain stage and reads its accepted values', () => {
  const send = vi.fn<(p: Extract<OutgoingMessage, { type: 'effect_editor' }>) => void>(), status = vi.fn();
  const editor = createEffectEditor({ enter: vi.fn(), active: () => true, send, status, blip: vi.fn(), cancel: vi.fn(),
    voice: () => [], applyVoice: vi.fn(), updatePreview: vi.fn(), preview: vi.fn(), stopPreview: vi.fn() });
  const chainRows = [0, 1, 2].map(i => ({ id: 'open:' + i, label: (i + 1) + '. Reverb, Amount, 50 percent', tooltip: 'Open this effect.' }));
  const receive = (page: string, rows: unknown[]) => {
    const packet = incomingMessageSchema.parse({ type: 'effect_editor_result', requestId: send.mock.lastCall![0].requestId,
      page, rows, revision: '1', chain: [], ok: true, title: 'Effects', message: '' });
    if (packet.type === 'effect_editor_result') editor.receive(packet);
  };
  editor.open('item', 'speaker', vi.fn());
  receive('chain', chainRows);
  editor.key('ArrowDown', '', false);
  editor.key('ArrowDown', '', false);
  expect(status).toHaveBeenLastCalledWith('3. Reverb, Amount, 50 percent');
  editor.key('Enter', '', false);
  expect(send.mock.lastCall![0].action).toBe('open:2');
  receive('2', [{ id: 'value', label: 'Amount, 50 percent', tooltip: 'Adjust amount.' }]);
  editor.key('Escape', '', false);
  receive('chain', chainRows.map((row, index) => index === 2 ? { ...row, label: '3. Reverb, Amount, 60 percent, bypassed' } : row));
  expect(status).toHaveBeenLastCalledWith('Effects, 3. Reverb, Amount, 60 percent, bypassed');
});

it('queues microphone shortcuts against accepted voice state and reads only each accepted value', () => {
  const send = vi.fn<(p: Extract<OutgoingMessage, { type: 'effect_editor' }>) => void>(), status = vi.fn();
  let voice = [{ effect: 'delay' as const, value: 0.001, amount: 0.1, bypass: false }];
  const editor = createEffectEditor({ enter: vi.fn(), active: () => false, quickActive: () => true,
    send, status, blip: vi.fn(), cancel: vi.fn(), voice: () => voice,
    applyVoice: chain => { voice = chain as typeof voice; },
    updatePreview: vi.fn(), preview: vi.fn(), stopPreview: vi.fn() });
  editor.adjustVoice(0, 'next');
  editor.adjustVoice(0, 'previous');
  expect(send).toHaveBeenCalledTimes(1);
  expect(send.mock.lastCall![0]).toMatchObject({ action: 'value:shortcutNext', voice });
  expect(status).not.toHaveBeenCalled();
  const receive = (value: number, displayValue: string) => {
    const packet = incomingMessageSchema.parse({ type: 'effect_editor_result', requestId: send.mock.lastCall![0].requestId,
      page: '0', rows: [{ id: 'value', label: 'Base delay, ' + displayValue, displayValue, tooltip: '' }],
      revision: 'voice', chain: [{ ...voice[0], value }], ok: true, title: 'Delay', message: '' });
    if (packet.type === 'effect_editor_result') editor.receive(packet);
  };
  receive(5.001, '50.01 milliseconds');
  expect(send).toHaveBeenCalledTimes(2);
  expect(send.mock.lastCall![0]).toMatchObject({ action: 'value:shortcutPrevious', voice: [{ ...voice[0], value: 5.001 }] });
  receive(0.001, '0.01 milliseconds');
  expect(voice[0].value).toBe(0.001);
  expect(status.mock.calls).toEqual([['50.01 milliseconds'], ['0.01 milliseconds']]);
});

it('moves the selected effect with Alt+Up and Alt+Down through its actions menu', () => {
  const t = interaction();
  const entry = (id: string, up: boolean) => ({ id, label: id, tooltip: '', contextActions: [
    ...(up ? [{ id: 'up', label: 'Move up', tooltip: '', page: '1', action: 'up' }] : []),
    { id: 'remove', label: 'Remove effect', tooltip: '', page: '1', action: 'remove' }] });
  t.key('Escape');
  t.reply([entry('open:0', false), entry('open:1', true)], '1', 'chain');
  t.key('ArrowDown');
  t.editor.key('ArrowDown', 'ArrowDown', false, false, true);
  expect(t.status).toHaveBeenLastCalledWith('It cannot move further.');
  t.editor.key('ArrowUp', 'ArrowUp', false, false, true);
  expect(t.send.mock.lastCall![0]).toMatchObject({ page: '1', action: 'up' });
});
