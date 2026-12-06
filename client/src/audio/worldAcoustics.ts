import type { WorldAcousticsMessage } from '../network/protocol';
import { voiceAcousticMix } from './voiceAcoustics';
import type { AcousticMix } from './acoustics';

/** Keep independent receipt clocks so unrelated deltas cannot restart cabin curves. */
export class WorldAcousticStore {
  private readonly entries = new Map<string, { source: WorldAcousticsMessage['upserts'][number]; receivedAt: number }>();

  constructor(private readonly now: () => number = () => performance.now()) {}

  apply(message: WorldAcousticsMessage): void {
    if (message.reset) this.clear();
    for (const identity of message.removedIds) this.entries.delete(identity);
    const receivedAt = this.now();
    for (const source of message.upserts) this.entries.set(source.id, { source, receivedAt });
  }

  mix(identity: string): AcousticMix {
    const entry = this.entries.get(identity);
    return entry ? voiceAcousticMix(entry.source, Math.max(0, this.now() - entry.receivedAt)) : { gain: 0, lowpassHz: 20_000 };
  }

  clear(): void {
    this.entries.clear();
  }
}
