import type { IncomingMessage } from '../network/protocol';
import type { ReleaseInfo } from './releaseVersion';

/** Acknowledge version preflight before accepting the admission snapshot. */
export function acceptWelcome(
  message: Extract<IncomingMessage, { type: 'welcome' }>,
  refreshForVersion: (info: ReleaseInfo) => boolean,
  acknowledge: () => void,
): boolean {
  if (refreshForVersion(message.serverInfo ?? {})) return false;
  if (!message.preflight) return true;
  acknowledge();
  return false;
}
