import { expect, it, vi } from 'vitest';
import { createContextActionRequests } from './contextActionRequests';

it('ignores an action menu reply after changing the selected user', () => {
  let selection = 'first';
  const send = vi.fn(() => true);
  const apply = vi.fn();
  const requests = createContextActionRequests({ send, context: () => selection, status: vi.fn(), refused: vi.fn() });
  requests.request(selection, apply);
  selection = 'second';
  requests.handle({ type: 'context_actions_result', requestId: 'user-actions-1', targetKind: 'user', targetId: 'first', actions: [] });
  expect(apply).not.toHaveBeenCalled();
  requests.request(selection, apply);
  expect(send).toHaveBeenLastCalledWith({ type: 'context_actions', requestId: 'user-actions-2', targetKind: 'user', targetId: 'second' });
  const result = { type: 'context_actions_result' as const, requestId: 'user-actions-2', targetKind: 'user' as const,
    targetId: 'second', actions: [], defaultDenial: 'Already here.' };
  requests.handle(result);
  expect(apply).toHaveBeenCalledExactlyOnceWith(result);
});

it('echoes the offered action and reports only the matching refusal', () => {
  const send = vi.fn(() => true);
  const refused = vi.fn();
  const requests = createContextActionRequests({ send, context: () => 'users:peer', status: vi.fn(), refused });
  const action = { id: 'future.action', data: { choice: 'opaque' } };
  requests.run({ targetKind: 'user', targetId: 'peer' }, { kind: 'interaction', action });
  expect(send).toHaveBeenCalledExactlyOnceWith({ type: 'context_action', requestId: 'context-action-1', targetKind: 'user', targetId: 'peer', action });
  const result = { type: 'context_action_result' as const, requestId: 'context-action-1', targetKind: 'user' as const,
    targetId: 'peer', ok: false, message: 'Action no longer available.' };
  requests.handle({ ...result, targetId: 'other' });
  expect(refused).not.toHaveBeenCalled();
  requests.handle(result);
  expect(refused).toHaveBeenCalledExactlyOnceWith(result.message);
});

it('opens the authorized builder editor only for the matching action target', () => {
  const send = vi.fn(() => true);
  const apply = vi.fn();
  const requests = createContextActionRequests({ send, context: () => 'landmarks:desk', status: vi.fn(), refused: vi.fn() });
  requests.run({ targetKind: 'builder', targetId: 'desk' }, {
    kind: 'interaction', action: { id: 'open-opaque', data: { kind: 'region' } },
  }, apply);
  const result = { type: 'context_action_result' as const, requestId: 'context-action-1',
    targetKind: 'builder' as const, targetId: 'desk', ok: true, message: '',
    next: { kind: 'client' as const, adapter: 'builder.open', data: { kind: 'region' } } };
  requests.handle({ ...result, targetKind: 'user' });
  expect(apply).not.toHaveBeenCalled();
  requests.handle(result);
  expect(apply).toHaveBeenCalledExactlyOnceWith(result);
});
