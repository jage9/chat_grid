import { connectEffectStages, disconnectEffectRuntime, effectTailSeconds, setEffectDistance, type EffectRuntime } from './effects';
import type { EnvironmentProfile } from './environmentProfiles';

export const ENVIRONMENT_FADE_SECONDS = 0.2;
export const ENVIRONMENT_RETIRE_MS = 400;

type Bus = { input: GainNode; output: GainNode; effects: EffectRuntime; refs: number; retire?: ReturnType<typeof setTimeout> };
export type EnvironmentBusLease = { input: GainNode; readonly tailSeconds: number; setDistance(distance: number): void; release(immediate?: boolean): void };

/** One effects graph per compatible listener/output route, after individual transmission. */
export class EnvironmentBusPool {
  private readonly buses = new Map<string, Bus>();
  private readonly destinations = new WeakMap<AudioNode, number>();
  private sequence = 0;

  constructor(private readonly context: AudioContext) {}

  acquire(profile: EnvironmentProfile, destination: AudioNode, layer: string, acousticRoute: string, isolateTail = false): EnvironmentBusLease {
    let destinationId = this.destinations.get(destination);
    if (destinationId === undefined) { destinationId = ++this.sequence; this.destinations.set(destination, destinationId); }
    const distanceDependent = profile.effects.some(stage => !stage.bypass && stage.effect === 'delay' && stage.amount > 0);
    const isolated = isolateTail && profile.effects.some(stage => !stage.bypass && ['delay', 'echo', 'reverb', 'flanger'].includes(stage.effect));
    // Distance is a smoothed parameter, never part of resource identity.
    const key = JSON.stringify([profile.id, profile.revision, destinationId, layer, distanceDependent || isolated ? acousticRoute : 'shared', isolated]);
    let bus = this.buses.get(key);
    if (!bus) {
      const input = this.context.createGain();
      let output: GainNode | undefined;
      let effects: EffectRuntime | undefined;
      try {
        output = this.context.createGain();
        effects = connectEffectStages(this.context, input, output, profile.effects);
        output.connect(destination);
        bus = { input, output, effects, refs: 0 };
        this.buses.set(key, bus);
      } catch (error) {
        input.disconnect(); output?.disconnect();
        if (effects) disconnectEffectRuntime(effects);
        throw error;
      }
    }
    const owned = bus;
    if (owned.retire !== undefined) {
      clearTimeout(owned.retire);
      owned.retire = undefined;
      owned.output.gain.cancelScheduledValues(this.context.currentTime);
      owned.output.gain.setValueAtTime(1, this.context.currentTime);
    }
    owned.refs++;
    let released = false;
    return {
      input: owned.input,
      get tailSeconds() { return effectTailSeconds(owned.effects); },
      setDistance: distance => setEffectDistance(owned.effects, distance),
      release: (immediate = false) => {
        if (released) return;
        released = true;
        if (--owned.refs) return;
        if (isolated && immediate) {
          this.buses.delete(key);
          owned.input.disconnect(); owned.output.disconnect(); disconnectEffectRuntime(owned.effects);
          return;
        }
        owned.output.gain.cancelScheduledValues(this.context.currentTime);
        owned.output.gain.setTargetAtTime(0, this.context.currentTime, ENVIRONMENT_FADE_SECONDS / 3);
        owned.retire = setTimeout(() => {
          if (owned.refs || this.buses.get(key) !== owned) return;
          this.buses.delete(key);
          owned.input.disconnect(); owned.output.disconnect(); disconnectEffectRuntime(owned.effects);
        }, ENVIRONMENT_RETIRE_MS);
      },
    };
  }

  get size(): number { return this.buses.size; }

  dispose(): void {
    for (const bus of this.buses.values()) {
      clearTimeout(bus.retire);
      bus.input.disconnect(); bus.output.disconnect(); disconnectEffectRuntime(bus.effects);
    }
    this.buses.clear();
  }
}

const pools = new WeakMap<AudioContext, EnvironmentBusPool>();
export function environmentBusPool(context: AudioContext): EnvironmentBusPool {
  let pool = pools.get(context);
  if (!pool) { pool = new EnvironmentBusPool(context); pools.set(context, pool); }
  return pool;
}
