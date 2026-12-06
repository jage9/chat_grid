import { afterEach, describe, expect, it, vi } from 'vitest';
import type { AudioEngine } from '../../../audio/audioEngine';
import { setEnvironmentResolver } from '../../../audio/sourceRenderer';
import { sourceRegistry } from '../../../audio/sourceRegistry';
import { type WorldItem } from '../../../state/gameState';
import {
  resolveElevatorAmbienceStart,
  shouldPlayElevatorAmbience,
  ElevatorAudioRuntime,
} from './runtime';

afterEach(() => vi.unstubAllGlobals());

it('registers moving cabin rendering, resolves its environment and releases it on layer disable', async () => {
  const param = () => ({ value: 0, setTargetAtTime: vi.fn(), setValueAtTime: vi.fn(), cancelScheduledValues: vi.fn() });
  const node = () => ({ context, connect: vi.fn(target => target), disconnect: vi.fn() });
  const context = {
    currentTime: 0, destination: {},
    createGain: () => ({ ...node(), gain: param() }),
    createBiquadFilter: () => ({ ...node(), frequency: param() }),
    createPanner: () => ({ ...node(), positionX: param(), positionY: param(), positionZ: param() }),
    createMediaElementSource: () => node(),
  };
  const pause = vi.fn();
  vi.stubGlobal('Audio', class {
    pause = pause; addEventListener = vi.fn(); removeEventListener = vi.fn(); load = vi.fn();
  });
  const audio = { context, getOutputDestinationNode: () => context.destination } as unknown as AudioEngine;
  const resolveEnvironment = vi.fn(() => ({}));
  setEnvironmentResolver(context as unknown as AudioContext, resolveEnvironment);
  const runtime = new ElevatorAudioRuntime(audio, path => path, () => ({ range: 15 }), () => null,
    () => ({ gain: 0.5, lowpassHz: 1000 }));
  const item = { ...elevator({ currentZ: 0 }), elevatorTravelZ: 3 };
  const listener = { x: 10, y: 10, z: 0 };
  await runtime.sync([item], listener);
  runtime.updateSpatialAudio(new Map([[item.id, item]]), listener);
  expect(resolveEnvironment).toHaveBeenCalledWith({ x: 10, y: 10, z: 3, acousticZoneId: 'elevator:elevator-1' }, listener);
  expect(sourceRegistry(context as unknown as AudioContext).sources.has('elevator:elevator-1')).toBe(true);
  await runtime.setLayerEnabled(false, [item], listener);
  expect(sourceRegistry(context as unknown as AudioContext).sources.size).toBe(0);
  expect(pause).toHaveBeenCalledOnce();
});

function elevator(params: Record<string, unknown>): WorldItem {
  return {
    id: 'elevator-1',
    type: 'elevator',
    title: 'Elevator',
    x: 10,
    y: 10,
    z: 0,
    createdBy: 'user-1',
    updatedBy: 'user-1',
    createdAt: 1,
    updatedAt: 1,
    version: 1,
    capabilities: [],
    params,
    occupiedOffsets: [{ x: 0, y: 0 }],
  };
}

describe('shouldPlayElevatorAmbience', () => {
  it('keeps cabin ambience for a passenger through closed and moving states', () => {
    const item = elevator({ currentZ: 0, state: 'moving', doorOpen: false });

    expect(shouldPlayElevatorAmbience(item, { x: 10, y: 10, z: 20 }, item.id, 15)).toBe(true);
  });

  it('loads a passing car at its transient height in either direction', () => {
    const item = { ...elevator({ currentZ: 0, state: 'moving', doorOpen: false }), elevatorTravelZ: 38 };
    expect(shouldPlayElevatorAmbience(item, { x: 10, y: 10, z: 40 }, null, 15)).toBe(true);
    item.params.currentZ = 80;
    expect(shouldPlayElevatorAmbience(item, { x: 10, y: 10, z: 40 }, null, 15)).toBe(true);
    expect(shouldPlayElevatorAmbience(item, { x: 10, y: 10, z: 0 }, null, 15)).toBe(false);
  });

  it('keeps outside ambience loaded through opening and closing on the same landing', () => {
    const open = elevator({ currentZ: 40, state: 'door_open', doorOpen: true });
    const closing = elevator({ currentZ: 40, state: 'closing', doorOpen: false });

    expect(shouldPlayElevatorAmbience(open, { x: 25, y: 10, z: 40 }, null, 15)).toBe(true);
    expect(shouldPlayElevatorAmbience(open, { x: 10, y: 10, z: 39 }, null, 15)).toBe(true);
    expect(shouldPlayElevatorAmbience(open, { x: 10, y: 10, z: 0 }, null, 15)).toBe(false);
    expect(shouldPlayElevatorAmbience(closing, { x: 10, y: 10, z: 40 }, null, 15)).toBe(true);
  });
});

describe('resolveElevatorAmbienceStart', () => {
  it('always chooses a nonzero point within a finite file', () => {
    expect(resolveElevatorAmbienceStart(18, 0)).toBe(0.01);
    expect(resolveElevatorAmbienceStart(18, 0.5)).toBeGreaterThan(0);
    expect(resolveElevatorAmbienceStart(18, 1)).toBeLessThan(18);
  });
});
