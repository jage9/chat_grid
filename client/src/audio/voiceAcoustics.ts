import type { VoiceAcousticSource, WorldAcousticsMessage } from '../network/protocol';
import { acousticBarrierMix, type AcousticMix } from './acoustics';

/** Interpolate only the barrier curves projected by the grid for this listener. */
export function voiceAcousticMix(source: VoiceAcousticSource, sinceReceivedMs: number, interpolate?: () => void): AcousticMix {
  let gain = source.gain;
  let lowpassHz = source.lowpassHz;
  for (const barrier of source.barriers) {
    const phase = barrier.phase;
    const progress = phase ? Math.min(1, Math.max(0, phase.elapsedMs + sinceReceivedMs) / phase.durationMs) : 0;
    if (phase && progress < 1) interpolate?.();
    const strength = phase ? (phase.state === 'closing' ? progress : 1 - progress) : barrier.strength;
    const mix = acousticBarrierMix(barrier.soundTransmission, barrier.occlusionLowpassHz, strength);
    gain *= mix.gain;
    lowpassHz = Math.min(lowpassHz, mix.lowpassHz);
  }
  return { gain, lowpassHz, position: sourcePosition(source) };
}

// World anchors always supply a point. Voices need an override only on an incline.
function sourcePosition(source: VoiceAcousticSource | WorldAcousticsMessage['upserts'][number]) {
  return 'x' in source ? source : source.position;
}
