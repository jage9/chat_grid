import type { AcousticTransmission, IncomingMessage } from '../network/protocol';
import { voiceAcousticMix } from './voiceAcoustics';
import type { SpatialAudioPosition } from './audioEngine';

type Snapshot = Extract<IncomingMessage, { type: 'world_acoustics' }>;

/** Session-owned grid projections; the device only interpolates supplied barriers. */
export class WorldAcousticPlans {
  private sources: Snapshot['sources'] = [];
  private receivedAt = 0;
  private generation = 0;
  private initialPlans = new WeakMap<AcousticTransmission, number>();

  replace(packet: Snapshot, now = performance.now()): void {
    this.generation += 1;
    this.sources = packet.sources;
    this.receivedAt = now;
  }

  clear(): void {
    this.sources = [];
    this.generation += 1;
  }

  mixPlan(plan: AcousticTransmission, receivedAt = this.receivedAt) {
    return voiceAcousticMix({ ...plan, id: '' }, Math.max(0, performance.now() - receivedAt));
  }

  environmentIds(position: {x: number; y: number; z: number; acousticZoneId?: string; acousticPlan?: AcousticTransmission | null; acousticSourceId?: string}) {
    if (position.acousticSourceId && !this.sources.some(source => source.id === position.acousticSourceId)) return undefined;
    if (position.acousticPlan?.sourceId) {
      const firstGeneration = this.initialPlans.get(position.acousticPlan);
      if (firstGeneration === undefined) this.initialPlans.set(position.acousticPlan, this.generation);
      if (firstGeneration !== undefined && firstGeneration < this.generation
        && !this.sources.some(source => source.id === position.acousticPlan?.sourceId)) return undefined;
    }
    const plan = (position.acousticSourceId ? this.sources.find(source => source.id === position.acousticSourceId) : undefined) ?? (position.acousticPlan?.sourceId ? this.sources.find(source => source.id === position.acousticPlan?.sourceId) : undefined) ?? position.acousticPlan ?? this.sources.find(source => source.x === position.x && source.y === position.y
      && source.z === position.z && (!position.acousticZoneId || source.acousticZoneId === position.acousticZoneId));
    return plan ? { sourceEnvironmentId: plan.sourceEnvironmentId, listenerEnvironmentId: plan.listenerEnvironmentId } : undefined;
  }

  mix(identity: string) {
    const source = this.sources.find(source => source.id === identity);
    return source ? this.mixPlan(source) : { gain: 0, lowpassHz: 20_000 };
  }

  at(position: SpatialAudioPosition) {
    if (position.acousticSourceId) return this.mix(position.acousticSourceId);
    if (position.acousticPlan) {
      const current = position.acousticPlan.sourceId ? this.sources.find(source => source.id === position.acousticPlan?.sourceId) : undefined;
      const firstGeneration = this.initialPlans.get(position.acousticPlan);
      if (firstGeneration === undefined) this.initialPlans.set(position.acousticPlan, this.generation);
      if (!current && firstGeneration !== undefined && firstGeneration < this.generation) return { gain: 0, lowpassHz: 20_000 };
      return current ? this.mixPlan(current) : this.mixPlan(position.acousticPlan, position.acousticReceivedAt ?? performance.now());
    }
    const source = this.sources.find(source => source.x === position.x && source.y === position.y
      && source.z === position.z && source.acousticZoneId === position.acousticZoneId);
    return source ? this.mixPlan(source) : { gain: 0, lowpassHz: 20_000 };
  }
}
