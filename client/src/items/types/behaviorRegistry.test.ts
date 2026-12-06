import { describe, expect, it } from 'vitest';
import { orderedBehaviorPlugins } from './behaviorRegistry';
import type { ItemBehaviorPlugin } from './runtimeShared';

const plugin = (id: string, order: number): ItemBehaviorPlugin => ({ id, order, create: () => ({}) });

describe('item behavior package registration', () => {
  it('orders independently of discovery order without mutating registrations', () => {
    const plugins = [plugin('b', 2), plugin('z', 1), plugin('a', 1)];
    expect(orderedBehaviorPlugins(plugins).map((entry) => entry.id)).toEqual(['a', 'z', 'b']);
    expect(plugins[0].id).toBe('b');
  });
  it('rejects duplicate identities and mode ownership', () => {
    expect(() => orderedBehaviorPlugins([plugin('a', 1), plugin('a', 2)])).toThrow('duplicate');
    expect(() => orderedBehaviorPlugins([
      { ...plugin('a', 1), modes: ['pianoUse'] }, { ...plugin('b', 2), modes: ['pianoUse'] },
    ])).toThrow('Duplicate item mode owner');
  });
});
