import { describe, expect, it } from 'vitest';
import { clientUpdateTarget, compareVersions } from './releaseVersion';

describe('release versions', () => {
  it('compares numerically', () => {
    expect(compareVersions('0.3.10', '0.3.9')).toBe(1);
    expect(compareVersions('0.3.9', '0.3.10')).toBe(-1);
    expect(compareVersions('1.0', '1.0.0')).toBe(0);
  });

  it('reloads only below the minimum, to the published build, once', () => {
    const grid = { serverVersion: '0.3.12', clientVersion: '0.3.11', minClientVersion: '0.3.10' };
    // A server-only release, an equal build and a newer build all carry on.
    expect(clientUpdateTarget('0.3.11', grid, '')).toBeNull();
    expect(clientUpdateTarget('0.3.10', grid, '')).toBeNull();
    expect(clientUpdateTarget('0.3.13', grid, '')).toBeNull();
    // An older build fetches the published one.
    expect(clientUpdateTarget('0.3.9', grid, '')).toBe('0.3.11');
    // A cache-busted reload that still loaded an old build stops instead of looping.
    expect(clientUpdateTarget('0.3.9', grid, '?v=0.3.11&t=123')).toBe('failed');
    // A grid that names no minimum never forces a reload.
    expect(clientUpdateTarget('0.1.0', { serverVersion: '0.3.12' }, '')).toBeNull();
  });
});
