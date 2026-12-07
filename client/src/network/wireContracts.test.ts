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

// The union picks a schema by type alone, so one probe covers every packet body.
it('rejects an unregistered packet type', () => {
  expect(incomingMessageSchema.safeParse({ ...responses[0].packet, type: 'unregistered_contract_probe' }).success).toBe(false);
});

// requestId typing belongs to each model's schema; its variants share it.
const correlated = [...new Map(responses.filter(row => 'requestId' in row.packet).map(row => [row.model, row])).values()];
it.each(correlated)('rejects a non-string requestId on $model', row => {
  expect(incomingMessageSchema.safeParse({ ...row.packet, requestId: 17 }).success).toBe(false);
});

it.each(sessions)('decodes actual server session flow: $scenario', row => {
  const parsed = incomingMessageSchema.safeParse(row.packet);
  expect(parsed.success, JSON.stringify(parsed.error?.issues)).toBe(true);
  if ('requestId' in row.packet) expect(parsed.data).toHaveProperty('requestId', row.packet.requestId);
});
