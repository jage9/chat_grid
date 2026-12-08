import type { WorldAcousticsMessage } from '../network/protocol';
import { voiceAcousticMix } from './voiceAcoustics';
import type { AcousticMix } from './acoustics';

/** Keep independent receipt clocks so unrelated deltas cannot restart cabin curves. */
export class WorldAcousticStore {
  listenerEnvironmentId: string | null = null;
  private readonly entries = new Map<string, { source: WorldAcousticsMessage['upserts'][number]; receivedAt: number }>();

  constructor(private readonly now: () => number = () => performance.now()) {}

  apply(message: WorldAcousticsMessage): void {
    if (message.reset) this.clear();
    if (message.listenerContext) this.listenerEnvironmentId = message.listenerContext.environmentId ?? null;
    for (const identity of message.removedIds) this.entries.delete(identity);
    const receivedAt = this.now();
    for (const source of message.upserts) this.entries.set(source.id, { source, receivedAt });
  }

  mix(identity: string): AcousticMix {
    const entry = this.entries.get(identity);
    return entry ? voiceAcousticMix(entry.source, Math.max(0, this.now() - entry.receivedAt)) : { gain: 0, lowpassHz: 20_000 };
  }

  /** Whether the grid planned this anchor, or any role of this owner. */
  planned(anchorOrOwnerId: string): boolean {
    if (this.entries.has(anchorOrOwnerId)) return true;
    const prefix = `${anchorOrOwnerId}:`;
    for (const identity of this.entries.keys()) if (identity.startsWith(prefix)) return true;
    return false;
  }

  environmentIds(identity: string): { sourceEnvironmentId?: string | null; listenerEnvironmentId?: string | null } | undefined {
    const source = this.entries.get(identity)?.source;
    return source && { sourceEnvironmentId: source.sourceEnvironmentId, listenerEnvironmentId: source.listenerEnvironmentId };
  }

  clear(): void {
    this.listenerEnvironmentId = null;
    this.entries.clear();
  }
}
