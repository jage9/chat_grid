import { expect, it, vi } from 'vitest';
import { createCommandComposeController } from './commandComposeController';
import { createCommandText } from './commandText';
import { incomingMessageSchema, type OutgoingMessage } from '../network/protocol';
import type { GameMode } from '../state/interfaceState';

it('applies a grid prompt and retains a private chat draft through denial and retry', () => {
  const state = { mode: 'listUsers' as GameMode, nicknameInput: '', cursorPos: 0 };
  const send = vi.fn<(packet: OutgoingMessage) => boolean>(() => true);
  const focusGrid = vi.fn(), status = vi.fn();
  const compose = createCommandComposeController({
    state, send, focusGrid, status,
    setReplace: vi.fn(), text: (_code, key, maxLength) => {
      state.nicknameInput = (state.nicknameInput + key).slice(0, maxLength);
      state.cursorPos = state.nicknameInput.length;
    },
    blip: vi.fn(), cancel: vi.fn(), confirm: vi.fn(),
  });
  const prompts = createCommandText(send, compose.open, vi.fn());
  prompts.open('openPrivateChat', 'peer');
  const request = send.mock.lastCall![0];
  if (request.type !== 'command_text_request') throw new Error('Expected a text prompt request.');
  const prompt = incomingMessageSchema.parse({
    type: 'command_text_result', commandId: 'openPrivateChat', requestId: request.requestId, ok: true,
    prompt: { title: 'Private to Alex', label: 'Message', initial: '', maxLength: 2, submitLabel: 'Send' },
  });
  if (prompt.type !== 'command_text_result') throw new Error('Expected a text prompt.');
  prompts.result(prompt);
  expect(compose.getTextEntry()).toMatchObject({ label: 'Private to Alex', maxLength: 2, submitLabel: 'Send' });
  expect(focusGrid).toHaveBeenCalledOnce();
  for (const key of ['h', 'i', '!']) compose.handle({ code: 'KeyI', key, ctrlKey: false });
  compose.handle({ code: 'Enter', key: 'Enter', ctrlKey: false });
  compose.handle({ code: 'Enter', key: 'Enter', ctrlKey: false, repeat: true });
  expect(send).toHaveBeenCalledTimes(2);
  const first = send.mock.lastCall![0];
  if (first.type !== 'chat_submit') throw new Error('Expected a chat submission.');
  expect(first).toMatchObject({ targetId: 'peer', message: 'hi' });
  compose.handleChatResult({ requestId: first.requestId, ok: false, message: 'Please retry.', private: true, action: false });
  expect(compose.getTextEntry()?.value).toBe('hi');
  expect(status.mock.lastCall).toEqual(['Please retry.']);
  compose.handle({ code: 'Enter', key: 'Enter', ctrlKey: false });
  const retried = send.mock.lastCall![0];
  if (retried.type !== 'chat_submit') throw new Error('Expected a chat submission.');
  expect(retried.requestId).not.toBe(first.requestId);
  compose.handleChatResult({ requestId: retried.requestId, ok: true, message: '', private: true, action: false });
  expect(state.mode).toBe('listUsers');
  expect(compose.getTextEntry()).toBeNull();
  expect(focusGrid).toHaveBeenCalledTimes(2);
});
