import { afterEach, beforeEach, expect, it, vi } from 'vitest';
import type { ConfirmationRequest } from '../input/confirmationController';
import type { OutgoingMessage } from '../network/protocol';
import type { GameMode } from '../state/interfaceState';
import { createItemTemplateController } from './itemTemplateController';

type Sent = Extract<OutgoingMessage, { type: 'item_template' }>;

beforeEach(() => { vi.useFakeTimers(); });
afterEach(() => { vi.useRealTimers(); });

function setup(touchControls = false) {
  const state: { mode: GameMode; nicknameInput: string; cursorPos: number } = { mode: 'normal', nicknameInput: '', cursorPos: 0 };
  const sent: Sent[] = [];
  const status = vi.fn(), cue = vi.fn(), record = vi.fn(), setReplace = vi.fn();
  const copied: string[] = [];
  const clipboard = { answer: 'copied' };
  const confirmations: ConfirmationRequest[] = [];
  const closed: ConfirmationRequest[] = [];
  const templates = createItemTemplateController({
    state, status, cue, record, touchControls: () => touchControls,
    copy: async text => { copied.push(text); return clipboard.answer; },
    setReplace, text: vi.fn(),
    send: packet => { sent.push(packet); return true; },
    confirm: request => { confirmations.push(request); state.mode = 'confirmYesNo'; },
    closeConfirmation: request => { closed.push(request); return true; },
    importOffer: () => ({ label: 'Import template', tooltip: 'Paste exported text.', maxLength: 65537 }),
  });
  const key = (code: string) => templates.handle({ code, key: code, ctrlKey: false, shiftKey: false, repeat: false });
  const reply = (packet: Sent, fields: { ok: boolean; message: string; text?: string; itemId?: string; previewToken?: string }) =>
    templates.result({ type: 'item_template_result', requestId: packet.requestId, action: packet.action, ...fields });
  return { state, sent, status, cue, record, setReplace, confirmations, closed, copied, clipboard, templates, key, reply };
}

it('opens exported text for copying and closes it on Escape', () => {
  const h = setup();
  h.templates.exportItem('item-1');
  expect(h.sent).toEqual([{ type: 'item_template', requestId: expect.any(String), action: 'export', itemId: 'item-1' }]);
  h.templates.result({ type: 'item_template_result', requestId: 'other', action: 'export', ok: true, message: 'Stale.', text: '{}' });
  expect(h.state.mode).toBe('normal');

  h.reply(h.sent[0], { ok: true, message: 'Template for Wheel is ready.', text: '{"version": 1}' });
  expect(h.state.mode).toBe('itemTemplateText');
  expect(h.state.nicknameInput).toBe('{"version": 1}');
  expect(h.templates.getTextEntry()).toMatchObject({ label: 'Template', value: '{"version": 1}', readOnly: true });
  expect(h.status.mock.lastCall).toEqual(['Template for Wheel is ready. Copy it with Control+C.']);
  h.key('Escape');
  expect(h.state.mode).toBe('normal');
  expect(h.templates.getTextEntry()).toBeNull();
  expect(h.status.mock.lastCall).toEqual(['Closed.']);
});

it('copies exported text from the touch button and closes on Cancel', async () => {
  const h = setup(true);
  h.templates.exportItem('item-1');
  h.reply(h.sent[0], { ok: true, message: 'Template for Wheel is ready.', text: '{"version": 1}' });
  expect(h.status.mock.lastCall).toEqual(['Template for Wheel is ready. Choose Copy.']);
  expect(h.templates.getTextEntry()).toMatchObject({ readOnly: true, submitLabel: 'Copy' });

  // The touch form's button submits as Enter and its Cancel as Escape.
  h.key('Enter');
  await vi.runAllTimersAsync();
  expect(h.copied).toEqual(['{"version": 1}']);
  expect(h.state.mode).toBe('itemTemplateText');
  expect(h.status.mock.lastCall).toEqual(['copied']);

  h.clipboard.answer = 'Could not copy. Check clipboard access and try again.';
  h.key('Enter');
  await vi.runAllTimersAsync();
  expect(h.status.mock.lastCall).toEqual(['Could not copy. Check clipboard access and try again.']);

  h.key('Enter');
  h.key('Escape');
  await vi.runAllTimersAsync();
  expect(h.state.mode).toBe('normal');
  expect(h.status.mock.lastCall).toEqual(['Closed.']);
});

it('reports a refused export without opening anything', () => {
  const h = setup();
  h.templates.exportItem('item-1');
  h.reply(h.sent[0], { ok: false, message: 'This item is protected from duplication.' });
  expect(h.state.mode).toBe('normal');
  expect(h.status.mock.lastCall).toEqual(['This item is protected from duplication.']);
  expect(h.cue.mock.lastCall).toEqual([false]);
});

it('previews pasted text, confirms with the server message and places the same text', () => {
  const h = setup();
  h.templates.openImport();
  expect(h.state.mode).toBe('itemTemplateText');
  expect(h.status.mock.lastCall).toEqual(['Edit Import template.']);
  h.key('Enter');
  expect(h.sent).toEqual([]);
  expect(h.status.mock.lastCall).toEqual(['Paste a template first.']);

  h.state.nicknameInput = '{"version": 1, "type": "widget"}';
  h.key('Enter');
  expect(h.sent).toEqual([{ type: 'item_template', requestId: expect.any(String), action: 'preview', text: '{"version": 1, "type": "widget"}' }]);
  vi.advanceTimersByTime(499);
  expect(h.status.mock.lastCall).toEqual(['Paste a template first.']);
  vi.advanceTimersByTime(1);
  expect(h.status.mock.lastCall).toEqual(['Checking template...']);

  h.reply(h.sent[0], { ok: true, message: 'Place Wheel, a widget, at 1, 2, 0, Ground floor? It has 1 rule and 1 variable.', previewToken: 'checked-1' });
  expect(h.confirmations.map(request => request.prompt)).toEqual(['Place Wheel, a widget, at 1, 2, 0, Ground floor? It has 1 rule and 1 variable.']);
  expect(h.confirmations[0].options).toBeUndefined();

  h.confirmations[0].onConfirm();
  expect(h.templates.getTextEntry()).toBeNull();
  h.templates.handle({ code: 'KeyA', key: 'a', ctrlKey: true, repeat: false, shiftKey: false });
  expect(h.status.mock.lastCall).toEqual(['Checking template...']);
  expect(h.sent[1]).toEqual({ type: 'item_template', requestId: expect.any(String), action: 'import', text: '{"version": 1, "type": "widget"}', previewToken: 'checked-1' });
  expect(h.sent[1].requestId).not.toBe(h.sent[0].requestId);
  h.reply(h.sent[1], { ok: true, message: 'You placed Wheel (widget) at 1, 2, 0, Ground floor.', itemId: 'new' });
  expect(h.state.mode).toBe('normal');
  expect(h.templates.getTextEntry()).toBeNull();
  expect(h.record.mock.calls).toEqual([['You placed Wheel (widget) at 1, 2, 0, Ground floor.']]);
});

it('keeps the draft when the grid refuses the preview or the placement', () => {
  const h = setup();
  h.templates.openImport();
  h.state.nicknameInput = 'not json';
  // Select all, then preview. After the refusal a typed letter must not replace the draft.
  h.templates.handle({ code: 'KeyA', key: 'a', ctrlKey: true, repeat: false, shiftKey: false });
  expect(h.setReplace.mock.lastCall).toEqual([true]);
  h.key('Enter');
  h.reply(h.sent[0], { ok: false, message: "This isn't template text. Paste a whole exported template." });
  expect(h.setReplace.mock.lastCall).toEqual([false]);
  expect(h.state.mode).toBe('itemTemplateText');
  expect(h.state.nicknameInput).toBe('not json');
  expect(h.status.mock.lastCall).toEqual(["This isn't template text. Paste a whole exported template."]);
  expect(h.cue.mock.lastCall).toEqual([false]);

  h.state.nicknameInput = '{}';
  h.key('Enter');
  h.reply(h.sent[1], { ok: true, message: 'Place it?', previewToken: 'first' });
  h.confirmations[0].onConfirm();
  h.reply(h.sent[2], { ok: false, message: 'The item footprint does not fit at this position.' });
  expect(h.state.mode).toBe('itemTemplateText');
  expect(h.state.nicknameInput).toBe('{}');
  expect(h.templates.getTextEntry()).toMatchObject({ value: '{}' });
  expect(h.status.mock.lastCall).toEqual(['The item footprint does not fit at this position.']);

  // Checking again confirms the new preview, never the one the grid refused.
  h.key('Enter');
  h.reply(h.sent[3], { ok: true, message: 'Place it here?', previewToken: 'second' });
  h.confirmations[1].onConfirm();
  expect(h.sent[4]).toMatchObject({ action: 'import', text: '{}', previewToken: 'second' });
});

it('declining the confirmation returns to the draft until Escape', () => {
  const h = setup();
  h.templates.openImport();
  h.state.nicknameInput = '{}';
  h.key('Enter');
  h.reply(h.sent[0], { ok: true, message: 'Place it?' });
  h.confirmations[0].onCancel();
  expect(h.sent).toHaveLength(1);
  expect(h.state.mode).toBe('itemTemplateText');
  expect(h.templates.getTextEntry()).toMatchObject({ value: '{}' });
  expect(h.status.mock.lastCall).toEqual(['Not placed. Back to Import template.']);
  h.key('Escape');
  expect(h.state.mode).toBe('normal');
  expect(h.templates.getTextEntry()).toBeNull();
});

it('ignores replies to a request cancelled with Escape or ended by teardown', () => {
  const h = setup();
  h.templates.openImport();
  h.state.nicknameInput = '{}';
  h.key('Enter');
  h.key('Escape');
  expect(h.state.mode).toBe('normal');
  expect(h.status.mock.lastCall).toEqual(['Cancelled.']);
  h.reply(h.sent[0], { ok: true, message: 'Place it?' });
  vi.advanceTimersByTime(1000);
  expect(h.confirmations).toEqual([]);
  expect(h.status.mock.lastCall).toEqual(['Cancelled.']);

  h.templates.openImport();
  h.state.nicknameInput = '{}';
  h.key('Enter');
  h.reply(h.sent[1], { ok: true, message: 'Place it?' });
  h.templates.reset();
  expect(h.closed).toEqual([h.confirmations[0]]);
  expect(h.state.mode).toBe('normal');
  h.confirmations[0].onConfirm();
  expect(h.sent).toHaveLength(2);
});

it('opens exported text only where export was asked and returns there', () => {
  const h = setup();
  h.state.mode = 'listItems';
  h.templates.exportItem('item-1');
  h.state.mode = 'chat';
  h.reply(h.sent[0], { ok: true, message: 'Ready.', text: '{}' });
  expect(h.state.mode).toBe('chat');
  expect(h.templates.getTextEntry()).toBeNull();

  h.state.mode = 'listItems';
  h.templates.exportItem('item-1');
  h.reply(h.sent[1], { ok: true, message: 'Ready.', text: '{}' });
  expect(h.state.mode).toBe('itemTemplateText');
  h.key('Enter');
  expect(h.state.mode).toBe('listItems');
});

it('leaves a newer screen alone when an export is slow and fails', () => {
  const h = setup();
  h.templates.exportItem('wheel');
  h.state.mode = 'chat';
  vi.advanceTimersByTime(500);
  h.reply(h.sent[0], { ok: false, message: 'Item not found.' });
  expect(h.status.mock.calls).toEqual([]);
  expect(h.state.mode).toBe('chat');
});

it('keeps edits made while a preview is pending and never offers the old text', () => {
  const h = setup();
  h.templates.openImport();
  h.state.nicknameInput = 'draft';
  h.key('Enter');
  h.state.nicknameInput = 'new draft';
  h.reply(h.sent[0], { ok: true, message: 'Place old draft?' });
  expect(h.confirmations).toEqual([]);
  expect(h.state.nicknameInput).toBe('new draft');
  h.key('Enter');
  expect(h.sent[1]).toMatchObject({ action: 'preview', text: 'new draft' });
});
