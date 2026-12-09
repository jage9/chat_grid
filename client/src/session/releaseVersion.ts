/** Compare two semantic versions numerically, so 0.3.10 is newer than 0.3.9. */
export function compareVersions(a: string, b: string): number {
  const parts = (version: string) => version.trim().split('.').map(part => Number.parseInt(part, 10) || 0);
  const left = parts(a), right = parts(b);
  for (let i = 0; i < Math.max(left.length, right.length); i++) {
    const difference = (left[i] ?? 0) - (right[i] ?? 0);
    if (difference) return Math.sign(difference);
  }
  return 0;
}

export type ReleaseInfo = { serverVersion?: string; clientVersion?: string; minClientVersion?: string };

/**
 * Decide whether this page must load a newer web app before joining.
 *
 * Only a build older than the grid's minimum reloads; newer releases are
 * optional. Returns the build to fetch, `failed` once a cache-busted reload for
 * that build still loaded an old one, or null to carry on.
 */
export function clientUpdateTarget(bundled: string, info: ReleaseInfo, pageQuery: string): string | 'failed' | null {
  const minimum = info.minClientVersion?.trim();
  if (!minimum || !bundled || compareVersions(bundled, minimum) >= 0) return null;
  const target = (info.clientVersion ?? minimum).trim();
  const params = new URLSearchParams(pageQuery);
  return params.get('v') === target && params.has('t') ? 'failed' : target;
}
