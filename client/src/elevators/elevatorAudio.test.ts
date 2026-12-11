import { describe, expect, it } from 'vitest';
import type { Elevator } from '../state/gameState';
import type { EffectStage } from '../audio/effects';
import { elevatorSchema } from '../network/domains/spaces';
import { elevatorAudioId, elevatorEmitter, resolveElevatorAmbienceStart, shouldPlayElevatorAmbience } from './elevatorAudio';

function elevator(landing: 0 | 80, live: Partial<NonNullable<Elevator['live']>> = {}): Elevator {
  return {
    id: 'elevator-1', name: 'Elevator', landingStopId: landing === 0 ? 'low' : 'high',
    stops: [{ id: 'low', x: 10, y: 10, z: 0 }, { id: 'high', x: 10, y: 10, z: 80 }],
    emitRange: 15, live: { state: 'idle', doorOpen: false, requestedStopIds: [], ...live },
  } as Elevator;
}

describe('shouldPlayElevatorAmbience', () => {
  it('keeps cabin ambience for a passenger through closed and moving states', () => {
    const car = elevator(0, { state: 'moving' });
    expect(shouldPlayElevatorAmbience(car, { x: 10, y: 10, z: 20 }, car.id)).toBe(true);
  });

  it('loads a passing car at its travel height in either direction', () => {
    for (const landing of [0, 80] as const) {
      const car = elevator(landing, { state: 'moving', travelZ: 38 });
      expect(shouldPlayElevatorAmbience(car, { x: 10, y: 10, z: 40 }, null)).toBe(true);
      expect(shouldPlayElevatorAmbience(car, { x: 10, y: 10, z: 0 }, null)).toBe(false);
      expect(shouldPlayElevatorAmbience(car, { x: 10, y: 10, z: 58 }, null)).toBe(true);
      expect(shouldPlayElevatorAmbience(car, { x: 10, y: 10, z: 59 }, null)).toBe(false);
    }
  });

  it('places a car crossing a floor where it is on its route', () => {
    const car = elevator(0, { state: 'moving', travelX: 60, travelY: 10, travelZ: 0 });
    expect(shouldPlayElevatorAmbience(car, { x: 61, y: 10, z: 0 }, null)).toBe(true);
    expect(shouldPlayElevatorAmbience(car, { x: 10, y: 10, z: 0 }, null)).toBe(false);
  });

  it('keeps outside ambience loaded on its landing but not a distant floor', () => {
    const open = elevator(80, { state: 'door_open', doorOpen: true });
    expect(shouldPlayElevatorAmbience(open, { x: 25, y: 10, z: 80 }, null)).toBe(true);
    expect(shouldPlayElevatorAmbience(open, { x: 10, y: 10, z: 79 }, null)).toBe(true);
    expect(shouldPlayElevatorAmbience(open, { x: 10, y: 10, z: 0 }, null)).toBe(false);
  });
});

describe('elevatorEmitter', () => {
  it('gives the exterior loop its own complete emitter settings', () => {
    const cabinEffects: EffectStage[] = [{ effect: 'low_pass', value: 25, amount: 100, bypass: false }];
    const outsideEffects: EffectStage[] = [{ effect: 'reverb', value: 75, amount: 50, bypass: false }];
    const car = elevatorSchema.parse({ ...elevator(0, { state: 'moving', travelX: 12, travelY: 14, travelZ: 30 }),
      emitVolume: 40, emitRange: 15, emitLoopDelay: 2, directional: true, emitEffects: cabinEffects,
      outsideEmitSound: 'sound:motor', outsideEmitVolume: 27, outsideEmitRange: 9,
      outsideEmitSoundSpeed: 70, outsideEmitSoundTempo: 80, outsideEmitInitialDelay: 3, outsideEmitLoopDelay: 4,
      outsideEmitEffects: outsideEffects, outsideDirectional: false, outsideFacing: 225 });
    const emitter = elevatorEmitter(car, '/motor.ogg', 'outsideEmit');
    expect([emitter.x, emitter.y, emitter.z]).toEqual([12, 14, 30]);
    expect(emitter.params).toEqual({ emitSound: '/motor.ogg', emitVolume: 27, emitRange: 9,
      emitSoundSpeed: 70, emitSoundTempo: 80, emitInitialDelay: 3, emitLoopDelay: 4,
      emitEffects: outsideEffects, directional: false, facing: 225 });
    expect(elevatorAudioId(car.id, 'outsideEmit')).toBe('elevator:elevator-1:outsideEmit');
    expect(elevatorEmitter(car, '/cabin.ogg').params).toMatchObject({ emitVolume: 40, emitRange: 15, emitLoopDelay: 2, directional: true, emitEffects: cabinEffects });
  });
  it('places the car sound at its travel height with its own settings', () => {
    const car = { ...elevator(0, { state: 'moving', travelZ: 12 }), emitVolume: 40, emitLoopDelay: 2 };
    const emitter = elevatorEmitter(car, 'https://example.test/hum.ogg');
    expect([emitter.x, emitter.y, emitter.z]).toEqual([10, 10, 12]);
    expect(emitter.params).toMatchObject({ emitSound: 'https://example.test/hum.ogg', emitVolume: 40, emitLoopDelay: 2, emitRange: 15 });
  });
});

describe('resolveElevatorAmbienceStart', () => {
  it('always chooses a nonzero point within a finite file', () => {
    expect(resolveElevatorAmbienceStart(18, 0)).toBe(0.01);
    expect(resolveElevatorAmbienceStart(18, 0.5)).toBeGreaterThan(0);
    expect(resolveElevatorAmbienceStart(18, 1)).toBeLessThan(18);
  });
});
