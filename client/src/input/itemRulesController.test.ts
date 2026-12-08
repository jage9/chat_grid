import { expect, it, vi } from 'vitest';
import type { GameMode } from '../state/interfaceState';
import { itemRulesAuthoringResultSchema } from '../network/protocol';
import { createItemRulesController } from './itemRulesController';

const kinds = [
  { kind: 'used', role: 'trigger', label: 'Used', help: 'Runs when someone uses this item.', fields: [] },
  { kind: 'say', role: 'action', label: 'Say', help: 'Send a line of text.', fields: [
    { id: 'text', label: 'Text', valueType: 'text', maxLength: 255, default: '', tooltip: 'The line to send.' },
    { id: 'to', label: 'To', valueType: 'list', options: ['actor', 'nearby'], default: 'nearby', tooltip: 'Who hears it.' },
  ] },
];

function setup() {
  const state = { mode: 'normal' as GameMode, nicknameInput: '', cursorPos: 0 };
  const send = vi.fn();
  const status = vi.fn();
  const back = vi.fn(() => { state.mode = 'normal'; });
  const controller = createItemRulesController({
    state, send, status, back, blip: vi.fn(), cue: vi.fn(), focusGrid: vi.fn(),
    applyTextInputEdit: vi.fn(), setReplaceTextOnNextType: vi.fn(),
  });
  const reply = (changes: Record<string, unknown> = {}) => controller.result(itemRulesAuthoringResultSchema.parse({
    type: 'item_rules_authoring_result', action: send.mock.lastCall?.[0].action, requestId: send.mock.lastCall?.[0].requestId,
    ok: true, itemId: 'bell', revision: '4', rules: [], variables: [], kinds, watching: false, ...changes,
  }));
  const press = (...codes: string[]) => { for (const code of codes) controller.handleInput(code, code.length === 1 ? code : ''); };
  return { state, send, status, back, controller, reply, press };
}

it('builds a rule on the device and saves it against the opened revision', () => {
  const test = setup();
  test.controller.open('bell');
  expect(test.send).toHaveBeenLastCalledWith(expect.objectContaining({ type: 'item_rules_authoring', action: 'inspect', itemId: 'bell' }));
  test.reply();
  expect(test.state.mode).toBe('itemRules');
  expect(test.status).toHaveBeenLastCalledWith('Rules. Add rule');

  test.press('Enter');
  expect(test.status).toHaveBeenLastCalledWith('Edit rule. Enabled, on');
  test.press('ArrowDown', 'ArrowDown', 'ArrowDown', 'Enter');
  expect(test.status).toHaveBeenLastCalledWith('Action. Kind, Say');
  test.press('ArrowDown', 'Enter');
  expect(test.state.mode).toBe('itemRulesEdit');
  test.state.nicknameInput = 'Ding {actor}';
  test.press('Enter');
  expect(test.state.mode).toBe('itemRules');
  expect(test.status).toHaveBeenLastCalledWith('Text, Ding {actor}');
  test.press('ArrowDown', 'ArrowRight');
  expect(test.status).toHaveBeenLastCalledWith('actor');

  test.press('Escape');
  test.press('ArrowDown', 'ArrowDown', 'ArrowDown', 'Enter');
  expect(test.send).toHaveBeenLastCalledWith(expect.objectContaining({
    action: 'save', expectedRevision: '4',
    rule: expect.objectContaining({ when: { kind: 'used', args: {} }, actions: [{ kind: 'say', args: { text: 'Ding {actor}', to: 'actor' } }] }),
  }));

  test.reply({ ok: false, message: 'Item changed. Review and retry.', revision: '5' });
  expect(test.status).toHaveBeenLastCalledWith('Item changed. Review and retry.');
  test.press('Enter');
  expect(test.send).toHaveBeenLastCalledWith(expect.objectContaining({ action: 'save', expectedRevision: '5' }));
});

it('asks before discarding an unsaved rule and turns watching off on close', () => {
  const test = setup();
  test.controller.open('bell');
  test.reply({ watching: true });
  test.press('Enter');
  test.press('Escape');
  expect(test.status).toHaveBeenLastCalledWith('Unsaved changes. Press Escape again to discard them.');
  test.press('Escape');
  expect(test.status).toHaveBeenLastCalledWith('Rules. Add rule');
  test.press('Escape');
  expect(test.send).toHaveBeenLastCalledWith(expect.objectContaining({ action: 'watch', watch: false }));
  expect(test.back).toHaveBeenCalled();
});
