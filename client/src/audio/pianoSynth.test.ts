import { sourceRegistry } from './sourceRegistry';
import { afterEach, beforeEach, describe, expect, it, vi } from 'vitest';
import { PianoSynth } from './pianoSynth';
import { ItemBehaviorRegistry } from '../items/types/behaviorRegistry';
import { itemBehaviorPlugin as pianoBehavior } from '../items/types/piano/plugin';
import type { ItemBehaviorDeps, ItemBehaviorPlugin } from '../items/types/runtimeShared';
import { createOnMessageHandler } from '../network/messageHandlers';
import { incomingMessageSchema, type IncomingMessage } from '../network/protocol';
import { createInitialState, type WorldItem } from '../state/gameState';

const spatial = vi.hoisted(() => ({
  applySpatialMixToNodes: vi.fn(),
  createSpatialPanner: vi.fn(),
  disconnectSpatialPanner: vi.fn(),
  resolveSpatialMix: vi.fn((options: { dx: number; dy: number; dz?: number; range: number; baseGain?: number }) => ({
    dx: options.dx,
    dy: options.dy,
    dz: options.dz ?? 0,
    distance: Math.hypot(options.dx, options.dy, options.dz ?? 0),
    gain: options.baseGain ?? 1,
  })),
  updateSpatialPanner: vi.fn(),
}));

vi.mock('./spatial', () => spatial);

type FakeParam = {
  value: number;
  setValueAtTime: (value: number) => void;
  exponentialRampToValueAtTime: (value: number) => void;
  linearRampToValueAtTime: (value: number) => void;
  setTargetAtTime: (value: number) => void;
  cancelScheduledValues: () => void;
};

function param(value = 0): FakeParam {
  return {
    value,
    setValueAtTime(next) { this.value = next; },
    exponentialRampToValueAtTime(next) { this.value = next; },
    linearRampToValueAtTime(next) { this.value = next; },
    setTargetAtTime(next) { this.value = next; },
    cancelScheduledValues() {},
  };
}

function createContext(): AudioContext {
  const context = {
    currentTime: 0,
    destination: {},
    createGain: () => {
      const node = {
        context,
        gain: param(),
        connect: (target: unknown) => target,
        disconnect: vi.fn(),
      };
      return node;
    },
    createBiquadFilter: () => ({
      context,
      type: 'lowpass',
      frequency: param(),
      Q: param(),
      connect: (target: unknown) => target,
      disconnect: vi.fn(),
    }),
    createOscillator: () => ({
      context,
      type: 'sine',
      frequency: param(),
      detune: param(),
      connect: (target: unknown) => target,
      disconnect: vi.fn(),
      start: vi.fn(),
      stop: vi.fn(),
    }),
    createBufferSource: () => ({
      context,
      buffer: null,
      connect: (target: unknown) => target,
      disconnect: vi.fn(),
      start: vi.fn(),
      stop: vi.fn(),
    }),
    createBuffer: (_channels: number, length: number) => ({
      getChannelData: () => new Float32Array(length),
    }),
    sampleRate: 48_000,
  } as unknown as AudioContext;
  return context;
}

function spatialSource() {
  let source = { x: 1, y: 2, z: 0, acousticZoneId: 'floor:0' };
  const value = {
    x: 1,
    y: 2,
    z: 0,
    range: 20,
    getPosition: () => source,
  };
  return {
    value,
    move(next: typeof source) { source = next; },
  };
}

beforeEach(() => {
  vi.useFakeTimers();
  vi.clearAllMocks();
  spatial.createSpatialPanner.mockImplementation((context: AudioContext) => ({
    context,
    connect: (target: unknown) => target,
  }));
  vi.stubGlobal('window', { setTimeout, clearTimeout });
});

afterEach(() => {
  vi.useRealTimers();
  vi.unstubAllGlobals();
});

describe('PianoSynth spatial voices', () => {
  it('updates a sustained note separately from its envelope as the source moves', () => {
    const context = createContext();
    const source = spatialSource();
    const synth = new PianoSynth();
    synth.noteOn(
      'key',
      'group',
      60,
      'piano',
      'poly',
      10,
      40,
      30,
      50,
      { audioCtx: context, destination: context.destination },
      source.value,
    );
    const listener = { x: 0, y: 0, z: 0, acousticZoneId: 'floor:0' };
    const resolveTransmission = vi.fn(() => ({ gain: 0.4, lowpassHz: 900 }));

    source.move({ x: 6, y: 2, z: 4, acousticZoneId: 'floor:40' });
    synth.updateSpatialAudio(listener, resolveTransmission);

    expect(resolveTransmission).toHaveBeenCalledWith(source.value.getPosition(), listener);
    expect(spatial.resolveSpatialMix).toHaveBeenLastCalledWith(expect.objectContaining({ dx: 6, dy: 2, dz: 4, baseGain: 0.4 }));
    expect(spatial.applySpatialMixToNodes).toHaveBeenLastCalledWith(expect.objectContaining({
      gainNode: expect.anything(),
      mix: expect.objectContaining({ dx: 6, dy: 2, dz: 4, gain: 0.4 }),
    }));

    synth.updateSpatialAudio(listener, () => ({ gain: 0.4, lowpassHz: 900, position: { x: 6.5, y: 2, z: 4.5 } }));
    expect(spatial.resolveSpatialMix).toHaveBeenLastCalledWith(expect.objectContaining({ dx: 6.5, dy: 2, dz: 4.5 }));
    synth.noteOff('key');
    source.move({ x: 8, y: 2, z: 4, acousticZoneId: 'floor:40' });
    synth.updateSpatialAudio(listener, resolveTransmission);
    expect(spatial.resolveSpatialMix).toHaveBeenLastCalledWith(expect.objectContaining({ dx: 8, dy: 2, dz: 4 }));
  });

  it('tracks short drum tails with the shared spatial panner until cleanup', () => {
    const context = createContext();
    const synth = new PianoSynth();
    synth.noteOn(
      'drum',
      'group',
      60,
      'drum_kit',
      'poly',
      1,
      22,
      12,
      68,
      { audioCtx: context, destination: context.destination },
      { x: 1, y: 0, z: 0, range: 20 },
    );

    synth.updateSpatialAudio({ x: 0, y: 0, z: 0, acousticZoneId: 'floor:0' });
    expect(spatial.applySpatialMixToNodes).toHaveBeenCalled();
    expect(spatial.disconnectSpatialPanner).not.toHaveBeenCalled();

    vi.advanceTimersByTime(5_000);
    expect(spatial.disconnectSpatialPanner).toHaveBeenCalledTimes(1);
  });
});


it('cancels held, releasing and drum resources when the source owner is released', () => {
  const context = createContext(); const synth = new PianoSynth();
  const play = (key: string, instrument: 'piano' | 'drum_kit') => synth.noteOn(key, 'owner', 60, instrument, 'poly', 1, 22, 12, 68,
    { audioCtx: context, destination: context.destination }, { x: 1, y: 0, z: 0, range: 20 });
  play('note', 'piano'); play('drum', 'drum_kit');
  synth.noteOff('note');
  expect(vi.getTimerCount()).toBeGreaterThan(0);
  sourceRegistry(context).releaseOwner('owner');
  expect(sourceRegistry(context).sources.size).toBe(0);
  expect(vi.getTimerCount()).toBe(0);
  expect(spatial.disconnectSpatialPanner).toHaveBeenCalledTimes(2);
});

it('releases every piano resource immediately while preserving an independent synth', () => {
  const context = createContext();
  const synth = new PianoSynth();
  const sibling = new PianoSynth();
  const play = (owner: PianoSynth, key: string, instrument: 'organ' | 'drum_kit') =>
    owner.noteOn(key, key, 60, instrument, 'poly', 1, 22, 12, 68,
      { audioCtx: context, destination: context.destination }, { x: 1, y: 0, z: 0, range: 20 });
  play(synth, 'preview', 'organ');
  play(synth, 'released', 'organ');
  play(synth, 'drum', 'drum_kit');
  play(sibling, 'sibling', 'organ');
  synth.noteOff('released');
  expect(sourceRegistry(context).sources.size).toBe(4);

  synth.stopAll();
  synth.stopAll();

  expect(sourceRegistry(context).sources.size).toBe(1);
  expect(vi.getTimerCount()).toBe(0);
  expect(spatial.disconnectSpatialPanner).toHaveBeenCalledTimes(3);
  sibling.stopAll();
  expect(sourceRegistry(context).sources.size).toBe(0);
});

it('retires a removed piano through the item packet and preserves another piano', async () => {
  const context = createContext();
  const oscillators = vi.spyOn(context, 'createOscillator');
  const state = createInitialState();
  state.session.setConnected(true);
  const item = (id: string): WorldItem => ({
    id, type: 'piano', title: id, x: 1, y: 0, z: 0,
    createdBy: 'owner', updatedBy: 'owner', createdAt: 1, updatedAt: 1,
    version: 1, capabilities: [], params: { instrument: 'organ', voiceMode: 'poly' },
    pianoPitchMap: Array.from({ length: 128 }, (_, midi) => midi),
    occupiedOffsets: [{ x: 0, y: 0 }],
  });
  const removed = item('removed');
  const sibling = item('sibling');
  const pending = item('pending');
  for (const piano of [removed, sibling, pending]) state.world.upsert('items', piano);
  const signalingSend = vi.fn();
  const ensureContext = vi.fn(async (): Promise<void> => {});
  let failCleanup = false;
  const continuousFailure = new Error('Continuous owner failed to release');
  const packageFailure = new Error('Package removal failed');
  const releaseContinuous = vi.fn(() => {
    if (failCleanup) throw continuousFailure;
  });
  const notifyRemoval = vi.fn((id: string) => {
    if (id === removed.id) throw packageFailure;
  });
  const failingBehavior: ItemBehaviorPlugin = {
    id: 'test-cleanup',
    order: 0,
    create: () => ({
      audio: {
        layer: 'item',
        runtime: {
          admissionBounds: source => source.id === removed.id && source.params.enabled !== false
            ? { minX: 0, minY: 0, maxX: 0, maxY: 0 } : undefined,
          activeItemIds: () => [],
          setLayerEnabled: vi.fn(),
          sync: vi.fn(async (): Promise<void> => {}),
          updateSpatialAudio: vi.fn(),
          cleanup: releaseContinuous,
          cleanupAll: vi.fn(),
        },
      },
      onItemRemoved: notifyRemoval,
    }),
  };
  const registry = new ItemBehaviorRegistry({
    state,
    signalingSend,
    isItemAudioEnabled: () => true,
    isSessionRunning: () => state.session.running,
    listener: () => ({ x: 0, y: 0, z: 0, acousticZoneId: 'floor:0' }),
    audio: {
      context, ensureContext, getOutputDestinationNode: () => context.destination,
      resolveSpatialTransmission: () => ({ gain: 1, lowpassHz: 20_000 }),
      registerSpatialUpdater: () => () => {},
      sfxUiBlip: vi.fn(), sfxUiCancel: vi.fn(),
    },
    updateStatus: vi.fn(),
    setReplaceTextOnNextType: vi.fn(),
  } as unknown as ItemBehaviorDeps, [failingBehavior, pianoBehavior]);
  const handle = createOnMessageHandler({
    state,
    refreshAudioSubscriptions: (force: boolean) => registry.refreshAudio(force),
    handleItemBehaviorIncomingMessage: (message: IncomingMessage) => registry.onIncomingMessage(message),
  } as unknown as Parameters<typeof createOnMessageHandler>[0]);
  const send = (message: unknown) => handle(incomingMessageSchema.parse(message));
  const note = (itemId: string, keyId: string, instrument: string, on = true) => send({
    type: 'item_piano_note', itemId, keyId, senderId: 'remote', midi: 60, on,
    instrument, voiceMode: 'poly', octave: 0, attack: 10, decay: 50, release: 20, brightness: 50,
    x: 1, y: 0, z: 0, emitRange: 15,
  });
  const sources = sourceRegistry(context).sources;
  const voices = () => [...sources.values()].filter(source => source.acousticAnchorId?.endsWith(':instrument'));
  const releaseSample = vi.fn();
  const unregisterSample = sourceRegistry(context).register({
    id: 'in-flight-sample', ownerId: removed.id, layer: 'world',
    acousticAnchorId: 'sound:other-playback', release: releaseSample,
  });
  const cleanupReport = vi.spyOn(console, 'error').mockImplementation(() => {});
  try {
    await registry.refreshAudio(true);
    await send({ type: 'item_piano_status', itemId: removed.id, sessionId: 'session', event: 'use_mode_entered' });
    expect(registry.handleModeInput('pianoUse', { code: 'KeyA', key: 'a', ctrlKey: false, shiftKey: false })).toBe(true);
    await note(removed.id, 'held', 'organ');
    await note(removed.id, 'released', 'organ');
    await note(removed.id, 'released', 'organ', false);
    await note(removed.id, 'drum', 'drum_kit');
    registry.onPropertyPreviewChange(removed, 'attack', 25);
    await Promise.resolve();
    const removedOscillators = oscillators.mock.results.map(result => result.value as OscillatorNode);
    await note(sibling.id, 'held', 'organ');
    expect(voices()).toHaveLength(4);
    expect(vi.getTimerCount()).toBe(3);
    await send({ type: 'item_upsert', item: { ...removed, params: { ...removed.params, enabled: false } } });
    expect(releaseContinuous).toHaveBeenCalledExactlyOnceWith(removed.id);
    expect(notifyRemoval).not.toHaveBeenCalled();
    expect(voices()).toHaveLength(4);
    await send({ type: 'item_upsert', item: removed });
    failCleanup = true;
    signalingSend.mockClear();

    let startSiblingPreview!: () => void;
    ensureContext.mockReturnValueOnce(new Promise<void>(resolve => { startSiblingPreview = resolve; }));
    registry.onPropertyPreviewChange(sibling, 'attack', 50);
    await send({ type: 'item_remove', itemId: removed.id });

    expect(cleanupReport).toHaveBeenCalledExactlyOnceWith(
      'Item audio removal failed', removed.id,
      expect.objectContaining({ errors: [continuousFailure, packageFailure] }),
    );
    expect(state.ui.mode).toBe('normal');
    expect(signalingSend).not.toHaveBeenCalled();
    expect(voices().map(source => source.ownerId)).toEqual([sibling.id]);
    expect(sources.has('in-flight-sample')).toBe(true);
    expect(releaseSample).not.toHaveBeenCalled();
    expect(vi.getTimerCount()).toBe(0);
    expect(removedOscillators.length).toBeGreaterThan(0);
    for (const oscillator of removedOscillators) expect(oscillator.disconnect).toHaveBeenCalledOnce();
    startSiblingPreview();
    await Promise.resolve();
    expect(voices()).toHaveLength(2);

    let startRemovedPreview!: () => void;
    ensureContext.mockReturnValueOnce(new Promise<void>(resolve => { startRemovedPreview = resolve; }));
    registry.onPropertyPreviewChange(pending, 'attack', 75);
    await send({ type: 'item_remove', itemId: pending.id });
    startRemovedPreview();
    await Promise.resolve();
    expect(vi.getTimerCount()).toBe(1);
    expect(voices().map(source => source.ownerId)).toEqual([sibling.id, sibling.id]);
  } finally {
    unregisterSample();
    registry.cleanup();
    cleanupReport.mockRestore();
  }
});

it('shares co-located held, releasing and drum voices while preserving independent envelopes and owners', () => {
  const context = createContext(); const synth = new PianoSynth();
  const position = { x: 2, y: 0, z: 0, acousticZoneId: 'floor:0', acousticAnchorId: 'item:piano:instrument' };
  const source = { x: 2, y: 0, z: 0, range: 20, getPosition: () => position };
  const play = (key: string, instrument: 'piano' | 'drum_kit', useTransmission = true) => synth.noteOn(key, 'owner', 60, instrument, 'poly', 1, 22, 12, 68,
    { audioCtx: context, destination: context.destination }, { ...source, useTransmission });
  play('held', 'piano'); play('released', 'piano'); play('drum', 'drum_kit');
  synth.noteOff('released');
  expect(sourceRegistry(context).sources.size).toBe(1);
  expect(spatial.createSpatialPanner).toHaveBeenCalledTimes(1);
  spatial.resolveSpatialMix.mockClear();
  synth.updateSpatialAudio({ x: 0, y: 0, z: 0, acousticZoneId: 'floor:0' }, () => ({ gain: 0.4, lowpassHz: 900 }));
  expect(spatial.resolveSpatialMix).toHaveBeenCalledOnce();
  vi.advanceTimersByTime(5000);
  expect(sourceRegistry(context).sources.size).toBe(1);
  expect(spatial.disconnectSpatialPanner).not.toHaveBeenCalled();
  play('monitor', 'piano', false);
  expect(sourceRegistry(context).sources.size).toBe(2);
  sourceRegistry(context).releaseOwner('owner');
  expect(sourceRegistry(context).sources.size).toBe(0);
  expect(vi.getTimerCount()).toBe(0);
  expect(spatial.disconnectSpatialPanner).toHaveBeenCalledTimes(2);
});
