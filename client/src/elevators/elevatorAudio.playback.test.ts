import { afterEach, describe, expect, it, vi } from 'vitest';
import { ElevatorAudio } from './elevatorAudio';
import { sourceRegistry } from '../audio/sourceRegistry';
import type { AudioEngine } from '../audio/audioEngine';
import type { Elevator } from '../state/gameState';
import { resolveEmitRates } from '../audio/emitRates';

function parameter(value = 0) {
  return { value, setTargetAtTime(next: number) { this.value = next; }, setValueAtTime(next: number) { this.value = next; }, cancelScheduledValues() {} };
}

class TestNode {
  gain = parameter(1);
  frequency = parameter(20_000);
  Q = parameter();
  positionX = parameter(); positionY = parameter(); positionZ = parameter();
  constructor(readonly context: TestContext) {}
  connect(target: TestNode) { return target; }
  disconnect() {}
}

class TestContext {
  currentTime = 0;
  destination = new TestNode(this);
  createGain = () => new TestNode(this);
  createBiquadFilter = () => new TestNode(this);
  createPanner = () => new TestNode(this);
  createMediaElementSource = () => new TestNode(this);
}

class TestMedia extends EventTarget {
  src = '';
  paused = true;
  duration = 10;
  currentTime = 0;
  playbackRate = 1;
  play = vi.fn(async () => { this.paused = false; });
  pause = vi.fn(() => { this.paused = true; });
  load = vi.fn(() => { this.dispatchEvent(new Event('loadedmetadata')); });
}

afterEach(() => { vi.unstubAllGlobals(); });

describe('elevator continuous playback', () => {
  it('owns two distinct loops, moves both, and removes or mutes each without leaving playback', async () => {
    const media: TestMedia[] = [];
    vi.stubGlobal('Audio', class extends TestMedia { constructor() { super(); media.push(this); } });
    vi.stubGlobal('window', { setTimeout, clearTimeout, location: { origin: 'https://grid.test' } });
    const context = new TestContext() as unknown as AudioContext;
    const audio = { context, ensureContext: async () => {}, getOutputDestinationNode: () => context.destination } as Pick<AudioEngine, 'context' | 'ensureContext' | 'getOutputDestinationNode'>;
    const car = { id: 'car', name: 'Lift', landingStopId: 'lobby', stops: [{ id: 'lobby', x: 0, y: 0, z: 0 }],
      emitSound: 'sound:cabin', emitVolume: 35, emitRange: 15, emitSoundSpeed: 50, emitSoundTempo: 50,
      emitInitialDelay: 0, emitLoopDelay: 0, emitEffects: [], directional: false, facing: 0,
      outsideEmitSound: 'sound:motor', outsideEmitVolume: 80, outsideEmitRange: 20,
      outsideEmitSoundSpeed: 70, outsideEmitSoundTempo: 80 } as Elevator;
    const cars = new Map([[car.id, car]]);
    const acousticMix = vi.fn((id: string) => ({ gain: id.endsWith(':outsideEmit') ? 1 : 0.2, lowpassHz: id.endsWith(':outsideEmit') ? 20_000 : 1000 }));
    const runtime = new ElevatorAudio({ audio, resolveSoundUrl: path => path, librarySoundUrl: reference => reference.replace('sound:', '/') + '.ogg',
      acousticMix, elevators: () => cars, occupiedElevatorId: () => null });
    try {
      await runtime.sync({ x: 1, y: 0, z: 0 });
      const registry = sourceRegistry(context);
      expect([...registry.sources.keys()].sort()).toEqual(['elevator:car:cabin', 'elevator:car:emit', 'elevator:car:outsideEmit']);
      const cabinLoop = media.find(element => element.src === '/cabin.ogg')!;
      let outsideLoop = media.find(element => element.src === '/motor.ogg')!;
      expect(cabinLoop.play).toHaveBeenCalledOnce();
      expect(outsideLoop.play).toHaveBeenCalledOnce();
      expect(cabinLoop.playbackRate).toBe(1);
      expect(outsideLoop.playbackRate).toBe(resolveEmitRates({ emitSoundSpeed: 70, emitSoundTempo: 80 }, {}).playbackRate);
      car.outsideEmitSound = 'sound:motor-two';
      await runtime.sync({ x: 1, y: 0, z: 0 });
      expect(outsideLoop.pause).toHaveBeenCalledOnce();
      expect(cabinLoop.pause).not.toHaveBeenCalled();
      outsideLoop = media.find(element => element.src === '/motor-two.ogg')!;
      expect(outsideLoop.play).toHaveBeenCalledOnce();
      car.live = { state: 'moving', doorOpen: false, requestedStopIds: [], travelX: 4, travelY: 3, travelZ: 8 };
      runtime.updateSpatialAudio({ x: 4, y: 3, z: 8 });
      expect(registry.sources.get('elevator:car:outsideEmit')?.position).toMatchObject({ x: 4, y: 3, z: 8 });
      expect(acousticMix).toHaveBeenCalledWith('elevator:car:outsideEmit');
      expect(acousticMix).toHaveBeenCalledWith('elevator:car:emit');
      car.outsideEmitSound = '';
      await runtime.sync({ x: 4, y: 3, z: 8 });
      expect(outsideLoop.pause).toHaveBeenCalledOnce();
      expect(cabinLoop.pause).not.toHaveBeenCalled();
      expect(registry.sources.has('elevator:car:outsideEmit')).toBe(false);
      runtime.setLayerEnabled(false);
      expect(cabinLoop.pause).toHaveBeenCalledOnce();
      expect(registry.sources.size).toBe(0);
      runtime.setLayerEnabled(true);
      await runtime.sync({ x: 4, y: 3, z: 8 });
      expect(registry.sources.size).toBe(2);
      car.emitRange = 1;
      car.outsideEmitSound = 'sound:motor';
      await runtime.sync({ x: 17, y: 3, z: 8 });
      expect([...registry.sources.keys()]).toEqual(['elevator:car:outsideEmit']);
      cars.clear();
      await runtime.sync({ x: 4, y: 3, z: 8 });
      expect(registry.sources.size).toBe(0);
    } finally { runtime.cleanupAll(); }
  });
});
