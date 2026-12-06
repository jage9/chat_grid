import { connectEffectStages, disconnectEffectRuntime, type EffectRuntime, type EffectStage } from './effects';
import { sourceRendererInput } from './sourceRenderer';

export type SourceEffects = { gain: GainNode; effectInput: GainNode; effectRuntime: EffectRuntime | null; effectKey: string };

/** Replace only this spatial instance's source processing, preserving its timeline. */
export function updateSourceEffects(output: SourceEffects, context: AudioContext, stages: readonly EffectStage[]): void {
  const key = JSON.stringify(stages);
  if (output.effectKey === key) return;
  output.effectInput.disconnect();
  disconnectEffectRuntime(output.effectRuntime);
  output.effectRuntime = connectEffectStages(context, output.effectInput, sourceRendererInput(output.gain), stages);
  output.effectKey = key;
}

export function disconnectSourceEffects(output: SourceEffects): void {
  output.effectInput.disconnect();
  disconnectEffectRuntime(output.effectRuntime);
}
