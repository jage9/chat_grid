import { connectEffectStages, disconnectEffectRuntime, effectTailSeconds, setEffectDistance, type EffectRuntime } from './effects';
import { environmentBusPool, ENVIRONMENT_FADE_SECONDS, ENVIRONMENT_RETIRE_MS, type EnvironmentBusLease } from './environmentBus';
import type { EnvironmentProfile } from './environmentProfiles';
import { createSpatialPanner, disconnectSpatialPanner } from './spatial';
import type { SourceIdentity, AudioPosition } from './sourceRegistry';

export type EnvironmentSelection = { sourceEnvironmentId?: string | null; listenerEnvironmentId?: string | null };
export type SourceEnvironmentResolver = (source: SourceIdentity, position?: AudioPosition) => { source?: EnvironmentProfile; listener?: EnvironmentProfile };
let resolver: SourceEnvironmentResolver | undefined;
export function configureSourceEnvironments(next: SourceEnvironmentResolver): void { resolver = next; }

export type TransmissionNodes = { gain: GainNode; occlusionFilter: BiquadFilterNode; panner: PannerNode };
type Branch = TransmissionNodes & { entry: GainNode; fade: GainNode; effects: EffectRuntime; listener?: EnvironmentBusLease; retire?: ReturnType<typeof setTimeout> };

function createTransmission(context: AudioContext, kind?: 'item' | 'ambiance'): TransmissionNodes {
  const gain = context.createGain();
  gain.gain.value = 0;
  let occlusionFilter: BiquadFilterNode | undefined;
  try {
    occlusionFilter = context.createBiquadFilter();
    return { gain, occlusionFilter, panner: createSpatialPanner(context, kind) };
  } catch (error) { gain.disconnect(); occlusionFilter?.disconnect(); throw error; }
}

/** Crossfade complete routes, preserving source → transmission → listener ordering. */
export class EnvironmentGraph {
  private readonly branches = new Set<Branch>();
  private current?: Branch;
  private key?: string;
  private initialOwned = false;

  get ownsInitialNodes(): boolean { return this.initialOwned; }
  get tailSeconds(): number {
    return Math.max(0, ...Array.from(this.branches, branch =>
      effectTailSeconds(branch.effects) + (branch.listener?.tailSeconds ?? 0)));
  }

  constructor(private readonly context: AudioContext, private readonly input: GainNode, private readonly destination: AudioNode,
    private readonly identity: SourceIdentity, private readonly initial: TransmissionNodes, private readonly kind?: 'item' | 'ambiance') {}

  update(position: AudioPosition | undefined, distance: number, apply: (nodes: TransmissionNodes) => void): void {
    const selection = resolver?.(this.identity, position);
    // Navigation uses the listener's room once, before panning, without delaying the cue.
    const navigation = this.identity.environmentMode === 'navigation';
    const source = navigation ? selection?.listener ?? selection?.source : selection?.source;
    const listener = selection?.listener?.id === source?.id ? undefined : selection?.listener;
    const eligible = this.identity.acousticAnchorId || position?.acousticAnchorId || this.identity.environmentSelection || this.identity.environmentMode;
    if (!this.current && !source && !listener && (!resolver || !eligible)) { apply(this.initial); return; }
    const key = JSON.stringify([source?.id, source?.revision, listener?.id, listener?.revision]);
    if (key !== this.key) {
      const profile = navigation && source
        ? { ...source, effects: source.effects.filter(stage => stage.effect !== 'delay') }
        : source;
      const branch = this.build(profile, listener, !this.current);
      apply(branch);
      if (this.current) {
        const old = this.current;
        old.fade.gain.setTargetAtTime(0, this.context.currentTime, ENVIRONMENT_FADE_SECONDS / 3);
        old.retire = setTimeout(() => this.release(old), ENVIRONMENT_RETIRE_MS);
        branch.fade.gain.value = 0;
        branch.fade.gain.setTargetAtTime(1, this.context.currentTime, ENVIRONMENT_FADE_SECONDS / 3);
      }
      this.current = branch;
      this.key = key;
    }
    for (const branch of this.branches) {
      apply(branch);
      setEffectDistance(branch.effects, distance);
      branch.listener?.setDistance(distance);
    }
  }

  private build(source: EnvironmentProfile | undefined, listener: EnvironmentProfile | undefined, first: boolean): Branch {
    const nodes = first ? this.initial : createTransmission(this.context, this.kind);
    let entry: GainNode | undefined;
    let fade: GainNode | undefined;
    let effects: EffectRuntime | undefined;
    let lease: EnvironmentBusLease | undefined;
    try {
      entry = this.context.createGain();
      fade = this.context.createGain();
      if (!first) fade.gain.value = 0;
      nodes.occlusionFilter.type = 'lowpass';
      if (listener) lease = environmentBusPool(this.context).acquire(listener, this.destination, this.identity.layer,
        this.identity.isolateEffects ? this.identity.id : this.identity.acousticAnchorId ?? this.identity.id, this.identity.isolateEffects);
      fade.connect(nodes.gain);
      // The fade belongs after source effects, so an outgoing tail cannot bypass it.
      effects = connectEffectStages(this.context, entry, fade, source?.effects ?? []);
      if (!first) nodes.gain.connect(nodes.occlusionFilter).connect(nodes.panner);
      if (first) { this.input.disconnect(nodes.gain); nodes.panner.disconnect(); }
      nodes.panner.connect(lease?.input ?? this.destination);
      this.input.connect(entry);
      const branch = { ...nodes, entry, fade, effects, listener: lease };
      this.branches.add(branch);
      if (first) this.initialOwned = true;
      return branch;
    } catch (error) {
      lease?.release(this.identity.isolateEffects); entry?.disconnect(); fade?.disconnect();
      if (effects) disconnectEffectRuntime(effects);
      if (!first) { nodes.gain.disconnect(); nodes.occlusionFilter.disconnect(); disconnectSpatialPanner(nodes.panner); }
      else { this.input.connect(nodes.gain); nodes.panner.disconnect(); nodes.panner.connect(this.destination); }
      throw error;
    }
  }

  private release(branch: Branch): void {
    if (!this.branches.delete(branch)) return;
    clearTimeout(branch.retire);
    // Disconnect only this branch: the stable input may feed another fading route.
    try { this.input.disconnect(branch.entry); } catch { /* Already disconnected by owner cleanup. */ }
    branch.entry.disconnect(); branch.fade.disconnect(); branch.gain.disconnect(); branch.occlusionFilter.disconnect(); disconnectSpatialPanner(branch.panner);
    disconnectEffectRuntime(branch.effects); branch.listener?.release(this.identity.isolateEffects);
  }

  dispose(): void { for (const branch of this.branches) this.release(branch); }
}
