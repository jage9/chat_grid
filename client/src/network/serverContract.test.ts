import { expect, it } from 'vitest';
import packets from './fixtures/serverPackets.json';
import { incomingMessageSchema } from './protocol';

it.each(packets)('decodes server-serialized $type without losing its declared payload', packet => {
  const decoded = incomingMessageSchema.safeParse(packet);
  expect(decoded.success, JSON.stringify(decoded.error?.issues)).toBe(true);
  expect(decoded.data).toMatchObject(packet);
});

import requestFixture from './fixtures/browserRequests.json';
import { browserRequests } from './fixtures/browserRequests';
it('keeps browser-typed requests synchronized with server validation inputs', () => {
  expect(browserRequests).toEqual(requestFixture);
});
