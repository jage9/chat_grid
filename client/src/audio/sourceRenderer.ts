import { OPEN_AIR_LOWPASS_HZ, applyAcousticLowpass, normalizeAcousticMix, type AcousticMix } from './acoustics';
import { createSpatialPanner, disconnectSpatialPanner, applySpatialMixToNodes, updateSpatialPanner, type SpatialMixResult } from './spatial';
import { sourceRegistry, type SourceIdentity, type RegisteredSource, type AudioPosition } from './sourceRegistry';

export type SourceRenderer = { gain: GainNode; occlusionFilter: BiquadFilterNode; panner: PannerNode };
const cleanup = new WeakMap<GainNode, () => void>();
const inputs = new WeakMap<GainNode, GainNode>();
const sources = new WeakMap<GainNode, RegisteredSource>();
const disposed = new WeakSet<GainNode>();

export function sourceRendererInput(gain: GainNode, context = gain.context as AudioContext): GainNode {
  let input = inputs.get(gain);
  if (!input) { input = context.createGain(); input.connect(gain); inputs.set(gain, input); }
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
    gain.connect(occlusionFilter).connect(panner).connect(destination);
    sourceRendererInput(gain, context);
    const renderer = { gain, occlusionFilter, panner }; registerSourceRenderer(renderer, context, identity); return renderer;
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
  inputs.get(renderer.gain)?.disconnect(); inputs.delete(renderer.gain);
  renderer.gain.disconnect(); renderer.occlusionFilter.disconnect(); disconnectSpatialPanner(renderer.panner);
}

/** Apply the shared transmission/filter/smoothing stage after domain-specific distance shaping. */
export function renderSource(renderer: SourceRenderer, context: AudioContext, mix: SpatialMixResult | null, transmission: AcousticMix, attackSeconds?: number, position?: AudioPosition): SpatialMixResult | null {
  const registered = sources.get(renderer.gain);
  if (registered && position) registered.position = position;
  const acoustic = normalizeAcousticMix(transmission);
  applyAcousticLowpass(context, renderer.occlusionFilter, acoustic.lowpassHz);
  const accepted = mix ? { ...mix, gain: mix.gain * acoustic.gain } : null;
  if (attackSeconds !== undefined) {
    renderer.gain.gain.setTargetAtTime(accepted?.gain ?? 0, context.currentTime, attackSeconds);
    updateSpatialPanner(renderer.panner, accepted);
  } else applySpatialMixToNodes({ audioCtx: context, gainNode: renderer.gain, pannerNode: renderer.panner, mix: accepted, transition: 'target' });
  return accepted;
}
