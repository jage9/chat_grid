import { describe, expect, it } from 'vitest';
import { createEnvironmentResolver } from './environment';
const effect = { effect: 'echo' as const, value: 50, amount: 50, bypass: false };
const point = { x: 1, y: 1, z: 0 };
const space = { id: 'platform:a', startX: 0, startY: 0, endX: 2, endY: 2, z: 0, effects: [effect] };

describe('projected environmental selection', () => {
  it('reads current effects after edits and removes deleted environments', () => {
    let spaces = [space];
    const resolve = createEnvironmentResolver(() => spaces, () => ({ sourceEnvironmentId: space.id }));
    expect(resolve(point, point).source?.effects).toEqual([effect]);
    spaces = [{ ...space, effects: [] }];
    expect(resolve(point, point).source).toBeUndefined();
    spaces = [];
    expect(resolve(point, point)).toEqual({ source: undefined, listener: undefined });
  });
  it('uses server membership even when local geometry would choose another environment', () => {
    const remote = { ...space, id: 'region:remote', startX: 100, endX: 102 };
    const resolve = createEnvironmentResolver(() => [space, remote], () => ({
      sourceEnvironmentId: remote.id, listenerEnvironmentId: null,
    }));
    expect(resolve(point, point)).toEqual({ source: { id: remote.id, effects: [effect] }, listener: undefined });
    const unavailable = createEnvironmentResolver(() => [space], () => undefined);
    expect(unavailable(point, point)).toEqual({ source: undefined, listener: undefined });
  });
});
