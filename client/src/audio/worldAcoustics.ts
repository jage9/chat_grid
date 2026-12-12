import type { SpatialAudioPosition } from './audioEngine';
import type { WorldAcousticsMessage } from '../network/protocol';
import { voiceAcousticMix } from './voiceAcoustics';
import type { AcousticMix } from './acoustics';

/** Keep independent receipt clocks so unrelated deltas cannot restart cabin curves. */
export class WorldAcousticStore {
  listenerEnvironmentId: string | null = null;
  /** Server-owned precise pose on an incline, absent on ordinary flat ground. */
  listenerPosition: { x: number; y: number; z: number } | null = null;
  /** Anchors the grid named for advance loading on the current teleport. */
  preparedIds: ReadonlySet<string> = new Set();
  private readonly entries = new Map<string, { source: WorldAcousticsMessage['upserts'][number]; receivedAt: number }>();

  constructor(
    private readonly now: () => number = () => performance.now(),
    private readonly interpolate?: () => void,
  ) {}

  apply(message: WorldAcousticsMessage): void {
    if (message.reset) this.clear();
    if (message.listenerContext) {
      this.listenerEnvironmentId = message.listenerContext.environmentId ?? null;
      this.listenerPosition = message.listenerContext.position ?? null;
    }
    if (message.preparedIds) this.preparedIds = new Set(message.preparedIds);
    for (const identity of message.removedIds) this.entries.delete(identity);
    const receivedAt = this.now();
    for (const source of message.upserts) this.entries.set(source.id, { source, receivedAt });
  }

  /** Preserve the grid zone while positioning sounds relative to the exact step. */
  listenerAt(cell: SpatialAudioPosition): SpatialAudioPosition {
    return this.listenerPosition ? { ...cell, ...this.listenerPosition } : cell;
  }

  mix(identity: string): AcousticMix {
    const entry = this.entries.get(identity);
    return entry ? voiceAcousticMix(entry.source, Math.max(0, this.now() - entry.receivedAt), this.interpolate) : { gain: 0, lowpassHz: 20_000 };
  }

  environmentIds(identity: string): { sourceEnvironmentId?: string | null; listenerEnvironmentId?: string | null } | undefined {
    const source = this.entries.get(identity)?.source;
    return source && { sourceEnvironmentId: source.sourceEnvironmentId, listenerEnvironmentId: source.listenerEnvironmentId };
  }

  /** Forget the finished teleport's prepared sources. */
  clearPrepared(): void {
    this.preparedIds = new Set();
  }

  clear(): void {
    this.listenerEnvironmentId = null;
    this.listenerPosition = null;
    this.clearPrepared();
    this.entries.clear();
  }
}
