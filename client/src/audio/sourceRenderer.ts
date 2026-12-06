import { OPEN_AIR_LOWPASS_HZ } from './acoustics';
import { createSpatialPanner, disconnectSpatialPanner } from './spatial';
import { connectEffectStages, disconnectEffectRuntime, type EffectStage, type EffectRuntime } from './effects';
import { sourceRegistry, type RegisteredSource, type SourceIdentity } from './sourceRegistry';

/** Rendering is independent of the adapter and its playback timeline. */
export type SourceRenderer = {
  gain: GainNode;
  occlusionFilter: BiquadFilterNode;
  panner: PannerNode;
};

export type RendererEnvironment = { id: string; effects: readonly EffectStage[] };
export type RendererEnvironments = { source?: RendererEnvironment; listener?: RendererEnvironment };
export type EnvironmentPosition = { x: number; y: number; z: number; acousticZoneId?: string };
export type EnvironmentResolver = (source: EnvironmentPosition, listener: EnvironmentPosition) => RendererEnvironments;
const resolvers = new WeakMap<AudioContext, EnvironmentResolver>();

export function setEnvironmentResolver(context: AudioContext, resolver: EnvironmentResolver): void {
  resolvers.set(context, resolver);
}

export function updateRendererEnvironments(
  renderer: SourceRenderer, source: EnvironmentPosition, listener: EnvironmentPosition,
): void {
  const resolver = resolvers.get(renderer.gain.context as AudioContext);
  const registration = registrations.get(renderer.gain);
  if (registration) registration.source.position = source;
  if (resolver) setRendererEnvironments(renderer, resolver(source, listener));
}
type Branch = { upstream: AudioNode; input: GainNode; fade: GainNode; effects: EffectRuntime; timer?: ReturnType<typeof setTimeout> };
type EnvironmentState = { key: string; branches: Set<Branch>; current: Branch[] };
const environments = new WeakMap<GainNode, EnvironmentState>();
const inputs = new WeakMap<GainNode, GainNode>();
const registrations = new WeakMap<GainNode, { source: RegisteredSource; unregister: () => void }>();

/** Adapter/source effects feed this endpoint, before environment and transmission. */
export function sourceRendererInput(gain: GainNode, context = gain.context as AudioContext): GainNode {
  let input = inputs.get(gain);
  if (!input) {
    input = context.createGain();
    input.connect(gain);
    inputs.set(gain, input);
  }
  return input;
}

function releaseBranch(state: EnvironmentState, branch: Branch): void {
  clearTimeout(branch.timer);
  branch.upstream.disconnect(branch.input);
  branch.input.disconnect();
  branch.fade.disconnect();
  disconnectEffectRuntime(branch.effects);
  state.branches.delete(branch);
}

/** Crossfade environment changes; matching source/listener environments run once. */
export function setRendererEnvironments(renderer: SourceRenderer, selection: RendererEnvironments): void {
  const key = JSON.stringify(selection);
  let state = environments.get(renderer.gain);
  if (state?.key === key) return;
  const context = renderer.gain.context as AudioContext;
  if (!state) {
    state = { key: '', branches: new Set(), current: [] };
    environments.set(renderer.gain, state);
    sourceRendererInput(renderer.gain).disconnect();
    renderer.occlusionFilter.disconnect();
  }
  const owned = state;
  const initial = state.current.length === 0;
  for (const branch of state.current) {
    branch.fade.gain.cancelScheduledValues(context.currentTime);
    branch.fade.gain.setTargetAtTime(0, context.currentTime, 0.2 / 3);
    branch.timer = setTimeout(() => releaseBranch(owned, branch), 400);
  }
  const makeBranch = (input: AudioNode, output: AudioNode, stages: readonly EffectStage[]): Branch => {
    const branchInput = context.createGain();
    const fade = context.createGain();
    fade.gain.value = initial ? 1 : 0;
    input.connect(branchInput);
    const effects = connectEffectStages(context, branchInput, fade, stages);
    fade.connect(output);
    if (!initial) fade.gain.setTargetAtTime(1, context.currentTime, 0.2 / 3);
    const branch = { upstream: input, input: branchInput, fade, effects };
    owned.branches.add(branch);
    return branch;
  };
  state.current = [
    makeBranch(sourceRendererInput(renderer.gain), renderer.gain, selection.source?.effects ?? []),
    makeBranch(renderer.occlusionFilter, renderer.panner,
      selection.listener?.id === selection.source?.id ? [] : selection.listener?.effects ?? []),
  ];
  state.key = key;
}

/** Source effects feed gain; transmission filtering precedes listener positioning. */
export function createSourceRenderer(
  context: AudioContext, destination: AudioNode, kind?: 'item' | 'ambiance',
  identity?: SourceIdentity,
): SourceRenderer {
  const gain = context.createGain();
  const occlusionFilter = context.createBiquadFilter();
  occlusionFilter.type = 'lowpass';
  occlusionFilter.frequency.value = OPEN_AIR_LOWPASS_HZ;
  gain.gain.value = 0;
  const panner = createSpatialPanner(context, kind);
  gain.connect(occlusionFilter).connect(panner).connect(destination);
  sourceRendererInput(gain, context);
  const renderer = { gain, occlusionFilter, panner };
  const registry = sourceRegistry(context);
  registerSourceRenderer(renderer, context, identity ?? {
    id: registry.allocateId(), ownerId: 'world', layer: kind === 'item' ? 'item' : 'world',
  });
  return renderer;
}

/** Adapters with their own envelopes can register the same rendering contract. */
export function registerSourceRenderer(renderer: SourceRenderer, context: AudioContext, identity?: SourceIdentity): void {
  if (registrations.has(renderer.gain)) return;
  const registry = sourceRegistry(context);
  const source: RegisteredSource = {
    ...(identity ?? { id: registry.allocateId(), ownerId: 'world', layer: 'world' }),
    release: () => disconnectSourceRenderer(renderer),
  };
  registrations.set(renderer.gain, { source, unregister: registry.register(source) });
}

/** Release only this spatial instance, leaving a shared adapter alive. */
export function disconnectSourceRenderer(renderer: SourceRenderer): void {
  registrations.get(renderer.gain)?.unregister();
  registrations.delete(renderer.gain);
  const state = environments.get(renderer.gain);
  if (state) {
    for (const branch of state.branches) releaseBranch(state, branch);
    environments.delete(renderer.gain);
  }
  renderer.gain.disconnect();
  inputs.get(renderer.gain)?.disconnect();
  inputs.delete(renderer.gain);
  renderer.occlusionFilter.disconnect();
  disconnectSpatialPanner(renderer.panner);
}
