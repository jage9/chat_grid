import { expect, it, vi } from 'vitest';
import { MessageDomains } from './messageDomains';

it('awaits typed handlers, rejects conflicts, and leaves unregistered packets to other domains', async () => {
  const domains = new MessageDomains();
  const handler = vi.fn(async () => {});
  domains.register('auth_result', handler);
  const message = { type: 'auth_result' as const, ok: true, message: 'Welcome' };
  expect(await domains.dispatch(message)).toBe(true);
  expect(handler).toHaveBeenCalledWith(message);
  expect(() => domains.register('auth_result', handler)).toThrow('Duplicate packet handler');
  expect(await domains.dispatch({ type: 'pong', clientSentAt: 0 })).toBe(false);
});
