import { ENVIRONMENT_RETIRE_MS } from './environmentBus';
type Output = { context: AudioContext; node: GainNode; layer: string; refs: number; retire?: ReturnType<typeof setTimeout> };
const outputs = new Set<Output>();
const destinations = new WeakMap<AudioNode, Map<string, Output>>();
let enabled: ((layer: string) => boolean) | undefined;

/** Layer preferences follow environmental processing, including lingering effect tails. */
export function configureSourceOutputLayers(resolve: (layer: string) => boolean): void {
  enabled = resolve;
  refreshSourceOutputLayers();
}

export function refreshSourceOutputLayers(): void {
  for (const output of outputs) output.node.gain.setTargetAtTime(output.refs && enabled?.(output.layer) !== false ? 1 : 0, output.context.currentTime, 0.02);
}

export function acquireSourceOutput(context: AudioContext, destination: AudioNode, layer: string): { destination: AudioNode; release(): void } {
  if (!enabled) return { destination, release: () => {} };
  let layers = destinations.get(destination);
  if (!layers) { layers = new Map(); destinations.set(destination, layers); }
  let output = layers.get(layer);
  if (!output) {
    const node = context.createGain();
    try {
      node.gain.value = enabled(layer) ? 1 : 0;
      node.connect(destination);
    } catch (error) { node.disconnect(); throw error; }
    output = { context, node, layer, refs: 0 };
    layers.set(layer, output); outputs.add(output);
  }
  const owned = output;
  if (owned.retire !== undefined) {
    clearTimeout(owned.retire);
    owned.retire = undefined;
    owned.node.gain.cancelScheduledValues(context.currentTime);
    owned.node.gain.setValueAtTime(enabled(layer) ? 1 : 0, context.currentTime);
  }
  owned.refs++;
  let released = false;
  return { destination: owned.node, release: () => {
    if (released) return;
    released = true;
    if (--owned.refs) return;
    // Environmental buses retire separately; silence their tail before disconnecting.
    owned.node.gain.setTargetAtTime(0, context.currentTime, 0.02);
    owned.retire = setTimeout(() => {
      if (owned.refs || layers.get(layer) !== owned) return;
      layers.delete(layer); outputs.delete(owned); owned.node.disconnect();
    }, ENVIRONMENT_RETIRE_MS);
  } };
}
