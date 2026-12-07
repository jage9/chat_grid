import { expect, it, vi } from 'vitest';
import { AudioDiagnostics } from './diagnostics';

it('rate limits each source/resource failure independently and permits later reports', () => {
  let now = 0;
  const sink = vi.fn();
  const diagnostics = new AudioDiagnostics(sink, () => now, 100);
  const issue = { sourceId: 'item:one', resource: '/missing', kind: 'missing-resource' as const };
  diagnostics.report(issue);
  diagnostics.report(issue);
  diagnostics.report({ ...issue, sourceId: 'item:two' });
  expect(sink).toHaveBeenCalledTimes(2);
  now = 100;
  diagnostics.report(issue);
  expect(sink).toHaveBeenCalledTimes(3);
});
