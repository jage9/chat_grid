import { expect, it } from 'vitest';
import cases from './fixtures/wireContracts.json';
import sessions from './fixtures/sessionContracts.json';
import { incomingMessageSchema } from './protocol';

const responses = cases.filter(row => row.direction === 'response');
it('covers every browser packet discriminator with authoritative server models', () => {
  const browserTypes = incomingMessageSchema.options.map(schema => schema.shape.type.value).sort();
  expect([...new Set(responses.map(row => row.packet.type))].sort()).toEqual(browserTypes);
});
it.each(responses)('decodes authoritative $model $variant', row => {
  const parsed = incomingMessageSchema.safeParse(row.packet);
  expect(parsed.success, JSON.stringify(parsed.error?.issues)).toBe(true);
  expect(parsed.data?.type).toBe(row.packet.type);
  if ('requestId' in row.packet) expect(parsed.data).toHaveProperty('requestId', row.packet.requestId);
});

it.each(responses)('rejects malformed $model $variant envelope and correlation', row => {
  expect(incomingMessageSchema.safeParse({ ...row.packet, type: 'unregistered_contract_probe' }).success).toBe(false);
  if ('requestId' in row.packet) {
    expect(incomingMessageSchema.safeParse({ ...row.packet, requestId: 17 }).success).toBe(false);
  }
});

it.each(sessions)('decodes actual server session flow: $scenario', row => {
  const parsed = incomingMessageSchema.safeParse(row.packet);
  expect(parsed.success, JSON.stringify(parsed.error?.issues)).toBe(true);
  if ('requestId' in row.packet) expect(parsed.data).toHaveProperty('requestId', row.packet.requestId);
});
