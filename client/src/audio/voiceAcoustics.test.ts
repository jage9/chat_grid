import { describe, expect, it } from 'vitest';
import { voiceAcousticMix } from './voiceAcoustics';
import type { VoiceAcousticSource } from '../network/protocol';

describe('grid-projected voice interpolation', () => {
  it('preserves wall transmission and combines both cabin barriers', () => {
    const source: VoiceAcousticSource = {
      id: 'speaker', gain: 0.7, lowpassHz: 9000,
      barriers: [
        { soundTransmission: 0.25, occlusionLowpassHz: 800, strength: 1 },
        { soundTransmission: 0.25, occlusionLowpassHz: 800, strength: 1 },
      ],
    };
    expect(voiceAcousticMix(source, 0)).toEqual({ gain: 0.7 * 0.25 * 0.25, lowpassHz: 800 });
  });

  it.each(['opening', 'arriving', 'closing'] as const)('smoothly interpolates a projected %s phase', state => {
    const source: VoiceAcousticSource = {
      id: 'speaker', gain: 1, lowpassHz: 20_000,
      barriers: [{
        soundTransmission: 0.25, occlusionLowpassHz: 800, strength: 1,
        phase: { id: 1, state, elapsedMs: 0, durationMs: 1000 },
      }],
    };
    const start = voiceAcousticMix(source, 0);
    const middle = voiceAcousticMix(source, 500);
    const end = voiceAcousticMix(source, 1000);
    expect(middle.gain).toBe(0.625);
    expect(middle.lowpassHz).toBeCloseTo(4000);
    expect(start.gain).toBe(state === 'closing' ? 1 : 0.25);
    expect(end.gain).toBe(state === 'closing' ? 0.25 : 1);
    expect(voiceAcousticMix(source, 2000)).toEqual(end);
  });
});
