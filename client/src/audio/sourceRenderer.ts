import { OPEN_AIR_LOWPASS_HZ, applyAcousticLowpass, normalizeAcousticMix, type AcousticMix } from './acoustics';
import { createSpatialPanner, disconnectSpatialPanner, applySpatialMixToNodes, updateSpatialPanner, type SpatialMixResult } from './spatial';
import { sourceRegistry, type SourceIdentity, type RegisteredSource, type AudioPosition } from './sourceRegistry';
import { EnvironmentGraph } from './environmentGraph';
import { acquireSourceOutput } from './sourceOutput';

export type SourceRenderer = { gain: GainNode; occlusionFilter: BiquadFilterNode; panner: PannerNode };
const cleanup = new WeakMap<GainNode, () => void>();
const inputs = new WeakMap<GainNode, GainNode>();
const sources = new WeakMap<GainNode, RegisteredSource>();
const disposed = new WeakSet<GainNode>();
const graphs = new WeakMap<GainNode, EnvironmentGraph>();
const outputs = new WeakMap<GainNode, () => void>();

export function sourceRendererInput(gain: GainNode, context = gain.context as AudioContext): GainNode {
  let input = inputs.get(gain);
  if (!input) {
    input = context.createGain();
    try { input.connect(gain); } catch (error) { input.disconnect(); throw error; }
    inputs.set(gain, input);
  }
  return input;
}

export function registerSourceRenderer(renderer: SourceRenderer, context: AudioContext, identity?: SourceIdentity): void {
  if (cleanup.has(renderer.gain)) return;
  const registry = sourceRegistry(context);
  const source = { ...(identity ?? { id: registry.allocateId(), ownerId: 'world', layer: 'world' }), release: () => disconnectSourceRenderer(renderer) };
  try {
    const unregister = registry.register(source);
    sources.set(renderer.gain, source);
    cleanup.set(renderer.gain, unregister);
  } catch (error) {
    disconnectSourceRenderer(renderer);
    throw error;
  }
}

/** Bind adapter ownership so deletion releases playback, listeners and graph together. */
export function ownSourceRenderer(renderer: SourceRenderer, releaseAdapter: () => void): void {
  const source = sources.get(renderer.gain);
  if (source) source.release = () => {
    try { releaseAdapter(); } finally { if (cleanup.has(renderer.gain)) disconnectSourceRenderer(renderer); }
  };
}

export function createSourceRenderer(context: AudioContext, destination: AudioNode, kind?: 'item' | 'ambiance', identity?: SourceIdentity): SourceRenderer {
  const gain = context.createGain(); gain.gain.value = 0;
  let occlusionFilter: BiquadFilterNode | undefined;
  let panner: PannerNode | undefined;
  try {
    occlusionFilter = context.createBiquadFilter(); occlusionFilter.type = 'lowpass'; occlusionFilter.frequency.value = OPEN_AIR_LOWPASS_HZ;
    panner = createSpatialPanner(context, kind);
    const output = identity ? acquireSourceOutput(context, destination, identity.layer) : { destination, release: () => {} };
    outputs.set(gain, output.release);
    gain.connect(occlusionFilter).connect(panner).connect(output.destination);
    sourceRendererInput(gain, context);
    const renderer = { gain, occlusionFilter, panner }; registerSourceRenderer(renderer, context, identity);
    graphs.set(gain, new EnvironmentGraph(context, sourceRendererInput(gain), output.destination, sources.get(gain)!, renderer, kind));
    return renderer;
  } catch (error) {
    if (occlusionFilter && panner) disconnectSourceRenderer({ gain, occlusionFilter, panner });
    else { gain.disconnect(); occlusionFilter?.disconnect(); }
    throw error;
  }
}

export function disconnectSourceRenderer(renderer: SourceRenderer): void {
  if (disposed.has(renderer.gain)) return;
  disposed.add(renderer.gain);
  cleanup.get(renderer.gain)?.(); cleanup.delete(renderer.gain);
  sources.delete(renderer.gain);
  const graph = graphs.get(renderer.gain);
  graph?.dispose(); graphs.delete(renderer.gain);
  outputs.get(renderer.gain)?.(); outputs.delete(renderer.gain);
  inputs.get(renderer.gain)?.disconnect(); inputs.delete(renderer.gain);
  if (!graph?.ownsInitialNodes) { renderer.gain.disconnect(); renderer.occlusionFilter.disconnect(); disconnectSpatialPanner(renderer.panner); }
}

/** Natural input completion retains the route until its serial effect tails drain. */
export function sourceRendererTailSeconds(renderer: SourceRenderer): number {
  return graphs.get(renderer.gain)?.tailSeconds ?? 0;
}

/** Apply the shared transmission/filter/smoothing stage after domain-specific distance shaping. */
export function renderSource(renderer: SourceRenderer, context: AudioContext, mix: SpatialMixResult | null, transmission: AcousticMix, attack?: number | 'one-shot', position?: AudioPosition): SpatialMixResult | null {
  const registered = sources.get(renderer.gain);
  if (registered && position) registered.position = position;
  const acoustic = normalizeAcousticMix(transmission);
  const accepted = mix ? { ...mix, gain: mix.gain * acoustic.gain } : null;
  if (attack === 'one-shot') {
    // Keep the brief onset independent of movement updates to the transmission gain.
    const input = sourceRendererInput(renderer.gain).gain;
    input.setValueAtTime(0, context.currentTime);
    input.setTargetAtTime(1, context.currentTime, 0.001);
  }
  const apply = (nodes: SourceRenderer) => {
    if (attack === 'one-shot') {
      nodes.gain.gain.setValueAtTime(accepted?.gain ?? 0, context.currentTime);
      nodes.occlusionFilter.frequency.setValueAtTime(acoustic.lowpassHz, context.currentTime);
      updateSpatialPanner(nodes.panner, accepted, true);
      return;
    }
    applyAcousticLowpass(context, nodes.occlusionFilter, acoustic.lowpassHz);
    if (attack !== undefined) {
      nodes.gain.gain.setTargetAtTime(accepted?.gain ?? 0, context.currentTime, attack);
      updateSpatialPanner(nodes.panner, accepted);
    } else applySpatialMixToNodes({ audioCtx: context, gainNode: nodes.gain, pannerNode: nodes.panner, mix: accepted, transition: 'target' });
  };
  const graph = graphs.get(renderer.gain);
  if (graph) graph.update(position, mix?.distance ?? 0, apply);
  else apply(renderer);
  return accepted;
}
