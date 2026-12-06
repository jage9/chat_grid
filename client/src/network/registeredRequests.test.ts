import { expect, it } from 'vitest';
import cases from './fixtures/requestExamples.json';
import { RegisteredRequests, registeredRequests } from './registeredRequests';

it.each(cases)('validates authoritative request $model $variant', row => {
  expect(registeredRequests.accepts(row.packet)).toBe(true);
});

it('rejects unknown envelopes, invalid correlation, scalar constraints and missing fields', () => {
  for (const value of [null, [], {}, { type: 'toString' }, { type: 'not_registered' },
    { type: 'item_piano_note', itemId: 'i', sessionId: 's', keyId: 'k', midi: 128, on: true },
    { type: 'item_use' }, { type: 'item_actions', requestId: 1 }]) {
    expect(registeredRequests.accepts(value)).toBe(false);
  }
});

it('supports a server-registered package schema without changing the central packet union', () => {
  const requests = new RegisteredRequests({ package_probe: {
    type: 'object', properties: { type: { const: 'package_probe' }, requestId: { type: 'string' }, amount: { type: 'integer', minimum: 0 } },
    required: ['type', 'requestId', 'amount'],
  } });
  expect(requests.accepts({ type: 'package_probe', requestId: 'r', amount: 3 })).toBe(true);
  expect(requests.accepts({ type: 'package_probe', requestId: 'r', amount: -1 })).toBe(false);
});
