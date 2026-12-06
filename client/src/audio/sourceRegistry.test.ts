import { expect, it, vi } from 'vitest';
import { SourceRegistry, sourceRegistry } from './sourceRegistry';

it('owns independent spatial sources sharing an asset or timeline and releases only their owner', () => {
  const registry = new SourceRegistry();
  const first = { id: 'speaker:1', ownerId: 'item:1', assetId: '/station', timelineId: 'station', layer: 'items', release: vi.fn() };
  const second = { ...first, id: 'speaker:2', ownerId: 'item:2', release: vi.fn() };
  const unregister = registry.register(first);
  registry.register(second);
  registry.listeners.set('human', { x: 0, y: 0, z: 0 });
  registry.releaseOwner('item:1');
  expect(first.release).toHaveBeenCalledOnce();
  expect(second.release).not.toHaveBeenCalled();
  expect([...registry.sources.keys()]).toEqual(['speaker:2']);
  unregister();
  expect(registry.sources.size).toBe(1);
  expect(registry.listeners.size).toBe(1);
});

it('keeps scene registrations scoped to each context', () => {
  const first = {} as AudioContext;
  expect(sourceRegistry(first)).toBe(sourceRegistry(first));
  expect(sourceRegistry(first)).not.toBe(sourceRegistry({} as AudioContext));
});

it('finishes owner cleanup after a release fails and preserves replacements', () => {
  const registry = new SourceRegistry();
  const replacement = { id: 'same', ownerId: 'next', layer: 'world', release: vi.fn() };
  registry.register({ id: 'broken', ownerId: 'old', layer: 'world', release: () => { throw new Error('release failed'); } });
  const unregister = registry.register({ id: 'same', ownerId: 'old', layer: 'world', release: () => {
    unregister();
    registry.register(replacement);
  } });
  registry.releaseOwner('old');
  expect([...registry.sources.values()]).toEqual([replacement]);
});
