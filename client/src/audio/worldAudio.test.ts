import { describe, expect, it, vi } from 'vitest';
import { type AudioEngine } from './audioEngine';
import { WorldAudioRouter } from './worldAudio';
import { worldSoundSchema } from '../network/protocol';

function createAudioMock() {
  return {
    setSpatialTransmissionResolver: vi.fn(),
    playSpatialSample: vi.fn(async () => undefined),
    playSpatialSampleAndWait: vi.fn(async () => undefined),
  } as unknown as AudioEngine;
}

const listener = { x: 1, y: 2, z: 0, acousticZoneId: 'elevator:car-1' };
const source = { x: 3, y: 4, z: 0, acousticZoneId: 'floor:0' };

describe('WorldAudioRouter', () => {
  it.each(['horizontal', 'vertical'] as const)('preserves the projected %s door plan on both sides', (orientation) => {
    const event = worldSoundSchema.parse({
      type: 'world_sound', sound: '/sounds/door_close.ogg', x: 4, y: 5, z: 0,
      acousticZoneId: 'floor:0', doorOrientation: orientation,
      acousticPlan: { gain: 0.25, lowpassHz: 1800, barriers: [] },
    });
    const positive = { x: 4, y: 5, z: 0, acousticZoneId: 'floor:0' };
    const negative = { ...positive, ...(orientation === 'horizontal' ? { y: 4 } : { x: 3 }) };
    for (const player of [negative, positive]) {
      const audio = createAudioMock();
      const router = new WorldAudioRouter(audio, () => player, () => true,
        () => event.acousticPlan!, () => true);
      router.playSample(event.sound, event);
      const [, emitter] = vi.mocked(audio.playSpatialSample).mock.calls[0];
      expect(emitter.acousticPlan).toEqual(event.acousticPlan);
      expect(orientation === 'horizontal' ? emitter.y : emitter.x)
        .toBe(orientation === 'horizontal' ? player.y : player.x);
    }
  });
  it('suppresses every world one-shot when its source zone is isolated', () => {
    const audio = createAudioMock();
    const router = new WorldAudioRouter(
      audio,
      () => listener,
      () => true,
      () => ({ gain: 0, lowpassHz: 800 }),
      () => false,
    );

    router.playSample('/sounds/steps/default/step-1.ogg', source);

    expect(audio.playSpatialSample).not.toHaveBeenCalled();
  });

  it('passes audible sources through the shared positional engine', () => {
    const audio = createAudioMock();
    const router = new WorldAudioRouter(
      audio,
      () => listener,
      () => true,
      () => ({ gain: 0.4, lowpassHz: 800 }),
      () => true,
    );

    router.playSample('/sounds/steps/default/step-1.ogg', { ...source, gain: 0.7, range: 12 });

    expect(audio.playSpatialSample).toHaveBeenCalledWith(
      '/sounds/steps/default/step-1.ogg',
      { ...source, gain: 0.7, range: 12 },
      listener,
      0.7,
      12,
    );
  });

  it('starts a landing sample at zero rider transmission so an opening door can reveal it', () => {
    const audio = createAudioMock();
    const router = new WorldAudioRouter(
      audio,
      () => listener,
      () => true,
      () => ({ gain: 0, lowpassHz: 800 }),
      () => true,
    );

    router.playSample('/sounds/elevator_open.ogg', source);

    expect(audio.playSpatialSample).toHaveBeenCalled();
  });

  it('suppresses every world one-shot when the world layer is disabled', () => {
    const audio = createAudioMock();
    const router = new WorldAudioRouter(
      audio,
      () => listener,
      () => false,
      () => ({ gain: 1, lowpassHz: 20_000 }),
      () => true,
    );

    router.playSample('/sounds/steps/default/step-1.ogg', source);

    expect(audio.playSpatialSample).not.toHaveBeenCalled();
  });
});
