import { connectEffectStages } from './effects';
import { AudioEngine, type SpatialPeerRuntime } from './audioEngine';
import { WorldAcousticStore } from './worldAcoustics';
import { afterEach, beforeEach, expect, it, vi } from 'vitest';
import { configureSourceEnvironments } from './environmentGraph';
import { EnvironmentProfiles } from './environmentProfiles';
import { environmentBusPool } from './environmentBus';
import { createSourceRenderer, disconnectSourceRenderer, renderSource, sourceRendererInput } from './sourceRenderer';
import { configureSourceOutputLayers, refreshSourceOutputLayers } from './sourceOutput';
import { SharedSourceRoutes } from './sharedSourceRoutes';
import { sourceRegistry } from './sourceRegistry';
import { AmbianceRuntime } from './ambianceRuntime';
import { createSpatialUpdates } from './spatialUpdates';
import { ItemEmitRuntime } from './itemEmitRuntime';
import { PianoSynth } from './pianoSynth';
import { RadioStationRuntime } from '../items/types/radio_station/runtime';
import { ElevatorAudio } from '../elevators/elevatorAudio';
import { createInitialState, type AmbianceRegion, type Elevator, type WorldItem } from '../state/gameState';
import { itemAudioId } from './worldAudioIdentity';
import { audioDiagnostics } from './diagnostics';
import { TravelatorPresentation } from '../input/travelatorMovement';
import { ItemBehaviorRegistry } from '../items/types/behaviorRegistry';
import type { ItemBehaviorDeps } from '../items/types/runtimeShared';
import type { AudioPreparation } from './teleportTransition';

const parameter = (value = 0) => ({ value,
  setValueAtTime: vi.fn(function (this: { value: number }, next: number) { this.value = next; }),
  setTargetAtTime: vi.fn(function (this: { value: number }, next: number) { this.value = next; }),
  cancelScheduledValues: vi.fn(),
  exponentialRampToValueAtTime: vi.fn(),
});
class Node {
  readonly connections = new Set<Node>();
  readonly gain = parameter(1);
  readonly frequency = parameter(20_000);
  readonly Q = parameter();
  readonly delayTime = parameter();
  readonly positionX = parameter(); readonly positionY = parameter(); readonly positionZ = parameter();
  type = '';
  constructor(readonly context: Context, readonly kind: string) { context.nodes.push(this); }
  connect = vi.fn((target: Node) => { this.connections.add(target); return target; });
  disconnect = vi.fn((target?: Node) => { if (target) this.connections.delete(target); else this.connections.clear(); });
}
class Context {
  readonly nodes: Node[] = [];
  readonly sampleRate = 48000;
  currentTime = 0;
  readonly destination = new Node(this, 'destination');
  createGain = () => new Node(this, 'gain');
  createBiquadFilter = () => new Node(this, 'filter');
  createPanner = () => new Node(this, 'panner');
  createDelay = () => new Node(this, 'delay');
  audio(): AudioContext { return this as unknown as AudioContext; }
}
function path(start: Node, end: Node, visited = new Set<Node>()): Node[] | undefined {
  if (start === end) return [end];
  if (visited.has(start)) return;
  visited.add(start);
  for (const next of start.connections) {
    const tail = path(next, end, visited);
    if (tail) return [start, ...tail];
  }
}
const mix = { dx: 2, dy: 0, dz: 0, distance: 2, gain: 0.5, pan: 0.2 };
let context: Context;
let profiles: EnvironmentProfiles;
beforeEach(() => {
  vi.useFakeTimers(); context = new Context(); profiles = new EnvironmentProfiles();
  for (const [id, value] of [['source', 25], ['listener', 75]] as const) profiles.set('region', id, [{ effect: 'low_pass', value, amount: 50, bypass: false }]);
  configureSourceOutputLayers(() => true);
});
afterEach(() => {
  for (const owner of new Set([...sourceRegistry(context.audio()).sources.values()].map(source => source.ownerId))) sourceRegistry(context.audio()).releaseOwner(owner);
  environmentBusPool(context.audio()).dispose();
  vi.runAllTimers(); vi.useRealTimers(); vi.unstubAllGlobals(); configureSourceEnvironments(() => ({}));
});
function renderer(id: string, anchor = id) {
  return createSourceRenderer(context.audio(), context.destination as unknown as AudioNode, 'item', { id, acousticAnchorId: anchor, ownerId: 'owner', layer: 'item' });
}
const transmit = (output: ReturnType<typeof renderer>, distance = 2) => renderSource(output, context.audio(), { ...mix, distance }, { gain: 0.4, lowpassHz: 1000 });
const listener = { x: 0, y: 0, z: 0, acousticZoneId: 'floor:0' };
const spatialConfig = () => ({ range: 15, directional: false, facingDeg: 0 });

function item(id: string, type: string, params: WorldItem['params'] = {}): WorldItem {
  return { ...listener, x: 1, id, type, title: id, params,
    createdBy: 'owner', updatedBy: 'owner', version: 1, createdAt: 1, updatedAt: 1, capabilities: [], occupiedOffsets: [{ x: 0, y: 0 }] };
}

class TestMedia extends EventTarget {
  src = '';
  paused = true;
  duration = 1;
  play = vi.fn(async () => { this.paused = false; });
  pause = vi.fn(() => { this.paused = true; });
  load = vi.fn();
  removeAttribute = vi.fn(() => { this.src = ''; });
}

function installMedia(prepare?: (element: TestMedia) => void) {
  const elements: TestMedia[] = [];
  const sources: Node[] = [];
  vi.stubGlobal('Audio', class extends TestMedia {
    constructor() { super(); prepare?.(this); elements.push(this); }
  });
  vi.stubGlobal('window', { setTimeout, clearTimeout, location: { origin: 'https://grid.example' } });
  Object.assign(context, { createMediaElementSource: () => {
    const source = new Node(context, 'media');
    sources.push(source);
    return source;
  } });
  const audio = new AudioEngine();
  vi.spyOn(audio, 'ensureContext').mockResolvedValue();
  Object.assign(audio, { audioCtx: context, worldGainNode: context.destination });
  return { audio, elements, sources };
}

function setupItemAudio(
  audio: AudioEngine,
  audioPreparation?: () => AudioPreparation | null,
  itemAcousticMix: (id: string) => { gain: number; lowpassHz: number } = () => ({ gain: 1, lowpassHz: 20_000 }),
) {
  const state = createInitialState();
  state.session.setConnected(true);
  state.player.applyPosition({ ...state.player.snapshot, ...listener });
  const updateStatus = vi.fn();
  const registry = new ItemBehaviorRegistry({
    state, audio, updateStatus,
    setReplaceTextOnNextType: vi.fn(),
    listener: () => state.player.snapshot,
    audioPreparation,
    isSessionRunning: () => state.session.running,
    resolveSoundUrl: (url: string) => url,
    itemAcousticMix,
  } as unknown as ItemBehaviorDeps);
  const owners = () => [...sourceRegistry(context.audio()).sources.values()].map(source => source.ownerId).sort();
  return { state, registry, owners, updateStatus };
}

it('releases and restores real package audio with its layer, item and world lifecycle', async () => {
  const { audio, elements } = installMedia();
  const { state, registry, owners } = setupItemAudio(audio);
  for (const source of [
    item('speaker', 'widget', { emitSound: '/speaker.ogg' }),
    item('station', 'radio_station', { emitSound: '/station.ogg' }),
    item('twin', 'radio_station', { emitSound: '/station.ogg' }),
  ]) state.world.upsert('items', source);
  const layers = { item: true, media: true, world: true, voice: true, navigation: true };
  await registry.applyAudioLayers(layers);
  expect(owners()).toEqual(['speaker', 'station', 'twin']);
  expect(elements).toHaveLength(2);

  const movedListener = { ...listener, x: 2, y: 1 };
  audio.updateSpatialSamples(movedListener);
  expect(sourceRegistry(context.audio()).listeners.get('local')).toBe(movedListener);
  await registry.applyAudioLayers({ ...layers, media: false });
  expect(owners()).toEqual(['speaker']);
  state.world.remove('items', 'speaker');
  expect(owners()).toEqual([]);
  registry.resetWorld();
  expect(owners()).toEqual([]);
  await registry.applyAudioLayers(layers);
  expect(owners()).toEqual(['station', 'twin']);
  registry.resetWorld();
  expect(owners()).toEqual([]);
});

it('mixes each newly connected radio once when several share a station', async () => {
  const { audio, elements } = installMedia();
  const radios = new Map(Array.from({ length: 16 }, (_, index) => {
    const radio = item(String(index), 'radio_station', { emitSound: 'https://grid.example/live' });
    return [radio.id, radio] as const;
  }));
  const mixed: string[] = [];
  const updates = createSpatialUpdates(() => runtime.updateSpatialAudio(radios, listener));
  Object.assign(audio, { requestSpatialUpdate: updates.request });
  const runtime = new RadioStationRuntime(audio, spatialConfig, radio => {
    mixed.push(radio.id);
    return { gain: 1, lowpassHz: 20000 };
  });
  await runtime.sync(radios.values(), listener);
  await vi.advanceTimersByTimeAsync(0);
  expect(elements).toHaveLength(1);
  expect(mixed).toEqual([...radios.keys()]);
  runtime.cleanupAll();
});

it.each(['stream', 'recording'] as const)('handles an ended playlist %s while idle', async entryKind => {
  const { audio, elements } = installMedia();
  const speaker = item('speaker', 'widget', { emitSound: 'sound:playlist' });
  speaker.soundPlayback = { kind: 'playlist', entryKind, url: 'https://grid.example/play', sequence: 1, elapsedMs: 0 };
  const items = new Map([[speaker.id, speaker]]);
  const updates = createSpatialUpdates(() => runtime.updateSpatialAudio(items, listener));
  Object.assign(audio, { requestSpatialUpdate: updates.request });
  const runtime = new ItemEmitRuntime(audio, url => url, spatialConfig);
  await runtime.sync(items.values(), listener);
  await vi.advanceTimersByTimeAsync(0);
  expect(elements[0].play).toHaveBeenCalledOnce();
  Object.assign(elements[0], { paused: true, ended: true });
  elements[0].dispatchEvent(new Event('ended'));
  await vi.advanceTimersByTimeAsync(0);
  expect(elements[0].play).toHaveBeenCalledTimes(entryKind === 'stream' ? 2 : 1);
  runtime.cleanupAll();
});

it('keeps paused media paused when a different emitter starts on its timer', async () => {
  const { audio, elements } = installMedia();
  const speaker = item('speaker', 'widget', { emitSound: '/music.ogg' });
  const delayed = item('delayed', 'widget', { emitSound: '/chime.ogg', emitInitialDelay: 1 });
  const radio = item('radio', 'radio_station', { emitSound: 'https://grid.example/live' });
  const items = new Map([speaker, delayed, radio].map(entry => [entry.id, entry]));
  const emitters = new ItemEmitRuntime(audio, url => url, spatialConfig);
  const radios = new RadioStationRuntime(audio, spatialConfig);
  const updates = createSpatialUpdates(() => {
    emitters.updateSpatialAudio(items, listener);
    radios.updateSpatialAudio(items, listener);
  });
  Object.assign(audio, { requestSpatialUpdate: updates.request });
  await emitters.sync([speaker, delayed], listener);
  await radios.sync([radio], listener);
  await vi.advanceTimersByTimeAsync(0);
  expect(elements.map(media => media.paused)).toEqual([false, true, false]);
  elements[0].pause();
  elements[2].pause();
  await vi.advanceTimersByTimeAsync(1000);
  expect(elements.map(media => media.paused)).toEqual([true, false, true]);
  emitters.cleanupAll();
  radios.cleanupAll();
});

it.each(['widget', 'radio_station'])('retries a failed %s even when movement coincides with failure', async type => {
  let reject!: (error: Error) => void;
  const { audio, elements } = installMedia(element => element.play.mockImplementationOnce(
    () => new Promise<void>((_, fail) => { reject = fail; }),
  ));
  const speaker = item('speaker', type, { emitSound: 'https://grid.example/play' });
  const items = new Map([[speaker.id, speaker]]);
  const updates = createSpatialUpdates(() => runtime.updateSpatialAudio(items, listener));
  let moved = false;
  Object.assign(audio, { requestSpatialUpdate: (delay?: number) => {
    if (delay && !moved) {
      moved = true;
      updates.request();
    }
    updates.request(delay);
  } });
  const runtime = type === 'radio_station' ? new RadioStationRuntime(audio, spatialConfig)
    : new ItemEmitRuntime(audio, url => url, spatialConfig);
  await runtime.sync(items.values(), listener);
  await vi.advanceTimersByTimeAsync(0);
  reject(new Error('Playback interrupted'));
  await vi.advanceTimersByTimeAsync(4999);
  expect(elements[0].play).toHaveBeenCalledOnce();
  await vi.advanceTimersByTimeAsync(1);
  expect(elements[0].play).toHaveBeenCalledTimes(2);
  runtime.cleanupAll();
});

it('retries failed playback locally and ignores an action captured before layer teardown', async () => {
  const { audio, elements } = installMedia(element => element.play.mockRejectedValueOnce(new Error('Temporary playback failure')));
  const { state, registry, updateStatus } = setupItemAudio(audio);
  const source = item('speaker', 'widget', { emitSound: '/speaker.ogg' });
  state.world.upsert('items', source);
  await registry.refreshAudio(true);
  const [action] = registry.getLocalItemActions(source);
  expect(action?.id).toBe('retry_audio');
  action!.run();
  expect(elements[0].play).toHaveBeenCalledTimes(2);
  expect(updateStatus).toHaveBeenCalledExactlyOnceWith('Retrying audio.');
  await registry.applyAudioLayers({ item: false, media: true, world: true, voice: true, navigation: true });
  action!.run();
  expect(elements[0].play).toHaveBeenCalledTimes(2);
  expect(updateStatus).toHaveBeenCalledOnce();
});

it('does not install a removed station when an awaited audio context becomes ready', async () => {
  const { audio, elements } = installMedia();
  const { state, registry, owners } = setupItemAudio(audio);
  state.world.upsert('items', item('station', 'radio_station', { emitSound: '/station.ogg' }));
  let finish = () => {};
  vi.mocked(audio.ensureContext).mockImplementationOnce(() => new Promise<void>(resolve => { finish = resolve; }));
  const pending = registry.refreshAudio();
  await Promise.resolve();
  state.world.remove('items', 'station');
  finish();
  await pending;
  expect(owners()).toEqual([]);
  expect(elements).toHaveLength(0);
  registry.resetWorld();
});

it('visits only nearby playback candidates on a movement refresh in a 608-item world', async () => {
  const { audio } = installMedia();
  const { state, registry, owners } = setupItemAudio(audio);
  const sources = [
    item('speaker', 'widget', { emitSound: '/speaker.ogg' }),
    item('station', 'radio_station', { emitSound: '/station.ogg' }),
  ];
  for (let i = 0; i < 608; i++) {
    const source = sources[i % sources.length];
    state.world.upsert('items', i < sources.length ? source : {
      ...source, id: `remote-${i}`, x: 500 + (i % 31) * 5, y: 500 + Math.floor(i / 31) * 5,
    });
  }
  await registry.refreshAudio();
  const scans = vi.spyOn(state.world.items, 'values');
  const emitter = vi.spyOn(ItemEmitRuntime.prototype, 'sync');
  const radio = vi.spyOn(RadioStationRuntime.prototype, 'sync');
  try {
    const next = { ...listener, x: 2, y: 1 };
    await registry.refreshAudio(false, next);
    expect(scans).not.toHaveBeenCalled();
    const visits = [emitter, radio].map(runtime => ({
      ids: Array.from(runtime.mock.lastCall![0], candidate => candidate.id),
      listener: runtime.mock.lastCall![1],
    }));
    expect(visits).toEqual([
      { ids: ['speaker'], listener: next }, { ids: ['station'], listener: next },
    ]);
    expect(owners()).toEqual(['speaker', 'station']);
  } finally {
    scans.mockRestore(); emitter.mockRestore(); radio.mockRestore();
    registry.resetWorld();
  }
});

it('plays prepared route sources as a teleport passes them, including one that starts late', async () => {
  const starts = new Map<TestMedia, () => void>();
  const { audio, elements } = installMedia(element => {
    element.play = vi.fn(() => new Promise<void>(resolve => starts.set(element, () => { element.paused = false; resolve(); })));
  });
  const media = new Map<TestMedia, Node>();
  Object.assign(context, { createMediaElementSource: (element: TestMedia) => {
    const source = new Node(context, 'media');
    media.set(element, source);
    return source;
  } });
  const store = new WorldAcousticStore();
  let preparation: AudioPreparation | null = null;
  const { state, registry, owners } = setupItemAudio(audio, () => preparation, id => store.mix(id));
  const place = (id: string, x: number) => ({ ...item(id, 'widget', { emitSound: `/${id}.ogg` }), x });
  for (const source of [place('origin', 1), place('edge', 18), place('passing', 50), place('brief', 75), place('destination', 101)]) {
    state.world.upsert('items', source);
  }
  const plan = (id: string, x: number) => ({ id: itemAudioId(id), x, y: 0, z: 0, acousticZoneId: 'floor:0', gain: 1, lowpassHz: 20_000, barriers: [] });
  const element = (id: string) => elements.find(candidate => candidate.src.includes(`/${id}.ogg`));
  const gain = (id: string) => path(media.get(element(id)!)!, context.destination)!.reduce((total, node) => total * node.gain.value, 1);
  const moveTo = async (x: number) => {
    state.player.applyPosition({ ...state.player.snapshot, x });
    await registry.refreshAudio(true);
    audio.updateSpatialSamples(state.player.snapshot);
  };
  store.apply({ type: 'world_acoustics', reset: true, upserts: [plan('origin', 1)], removedIds: [] });
  await registry.refreshAudio(true);
  // The edge source is preloaded at the origin, but out of the grid's range there.
  expect(owners()).toEqual(['edge', 'origin']);

  // The grid plans every source on the route and prepares only those heard for long enough.
  store.apply({ type: 'world_acoustics', reset: false, removedIds: [],
    upserts: [plan('edge', 18), plan('passing', 50), plan('brief', 75), plan('destination', 101)],
    preparedIds: [itemAudioId('passing'), itemAudioId('destination')] });
  preparation = { ids: store.preparedIds };
  await moveTo(0);
  expect(owners()).toEqual(['destination', 'edge', 'origin', 'passing']);
  expect(gain('passing')).toBe(0);
  for (const [media, start] of starts) if (media !== element('passing')) start();

  // The already-loaded edge source is audible on a brief crossing.
  await moveTo(18);
  expect(gain('edge')).toBeGreaterThan(0);

  // A prepared source whose playback starts late joins without a restart.
  const passing = element('passing')!;
  await moveTo(50);
  expect(passing.paused).toBe(true);
  expect(gain('passing')).toBeGreaterThan(0);
  starts.get(passing)!();
  await moveTo(51);
  expect(passing.paused).toBe(false);
  expect(passing.play).toHaveBeenCalledOnce();
  expect(gain('passing')).toBeGreaterThan(0);

  // An unprepared source on the route is not opened, even in range.
  await moveTo(75);
  expect(owners()).toEqual(['destination', 'passing']);
  expect(gain('passing')).toBe(0);

  // Arrival keeps the prepared destination element and releases the rest.
  await moveTo(101);
  preparation = null;
  await registry.refreshAudio(true);
  expect(owners()).toEqual(['destination']);
  expect(gain('destination')).toBeGreaterThan(0);
  expect(element('destination')!.play).toHaveBeenCalledOnce();
  expect(elements).toHaveLength(4);
  registry.resetWorld();
});

it('releases prepared sources when a teleport is cancelled or the world is reset', async () => {
  const { audio } = installMedia();
  let preparation: AudioPreparation | null = { ids: new Set([itemAudioId('destination')]) };
  const { state, registry, owners } = setupItemAudio(audio, () => preparation);
  state.world.upsert('items', { ...item('destination', 'widget', { emitSound: '/destination.ogg' }), x: 101 });
  await registry.refreshAudio(true);
  expect(owners()).toEqual(['destination']);
  preparation = null;
  await registry.refreshAudio(true);
  expect(owners()).toEqual([]);

  const store = new WorldAcousticStore();
  store.apply({ type: 'world_acoustics', reset: false, upserts: [], removedIds: [], preparedIds: [itemAudioId('destination')] });
  store.apply({ type: 'world_acoustics', reset: true, upserts: [], removedIds: [] });
  expect(store.preparedIds.size).toBe(0);
  registry.resetWorld();
});

it('keeps the exact warm and active margins', async () => {
  const { audio } = installMedia();
  const { state, registry, owners } = setupItemAudio(audio);
  for (const source of [
    item('emit', 'widget', { emitSound: '/speaker.ogg', emitRange: 5 }),
    item('radio', 'radio_station', { emitSound: '/station.ogg', emitRange: 5 }),
  ]) state.world.upsert('items', { ...source, x: 11 });
  await registry.refreshAudio();
  expect(owners()).toEqual([]);
  await registry.refreshAudio(false, { ...listener, x: 1 });
  expect(owners()).toEqual(['emit', 'radio']);
  await registry.refreshAudio(false, { ...listener, x: -2 });
  expect(owners()).toEqual(['emit', 'radio']);
  await registry.refreshAudio(false, { ...listener, x: -3 });
  expect(owners()).toEqual([]);
  registry.resetWorld();
});

it('positions carried recordings and stations at the grid anchor between cell updates', async () => {
  const { audio } = installMedia();
  audio.setSpatialMode('hrtf');
  const store = new WorldAcousticStore();
  const { state, registry } = setupItemAudio(audio, undefined, id => store.mix(id));
  for (const type of ['widget', 'radio_station']) {
    state.world.upsert('items', { ...item(type, type, { emitSound: '/' + type + '.ogg' }), carrierId: 'peer' });
  }
  await registry.refreshAudio(true);
  for (const x of [1.2, 1.5, 0.5, -0.5]) {
    store.apply({ type: 'world_acoustics', reset: false, removedIds: [], upserts: ['widget', 'radio_station'].map(id => ({
      ...listener, id: itemAudioId(id), x, z: 0.5, gain: 1, lowpassHz: 20_000, barriers: [],
    })) });
    audio.updateSpatialSamples(listener);
    const panners = context.nodes.filter(node => node.kind === 'panner');
    expect(panners.map(node => [node.positionX.value, node.positionY.value])).toEqual([[x, 0.5], [x, 0.5]]);
  }
  registry.resetWorld();
});

it('reindexes carried and moved sources and replaces their old admission entries on restore', async () => {
  const { audio } = installMedia();
  const { state, registry, owners } = setupItemAudio(audio);
  const carried = { ...item('carried', 'widget', { emitSound: '/carried.ogg' }), x: 100, carrierId: 'peer' };
  const peer = { id: 'peer', x: 100, y: 0, z: 0, nickname: 'Carrier', facingDeg: 0, acousticZoneId: 'floor:0' };
  state.world.upsert('items', carried);
  state.world.upsert('peers', peer);
  await registry.refreshAudio();
  expect(owners()).toEqual([]);
  const emitter = vi.spyOn(ItemEmitRuntime.prototype, 'sync');
  try {
    state.world.upsert('peers', { ...peer, x: 1 });
    await registry.refreshAudio(true);
    expect(Array.from(emitter.mock.lastCall![0], candidate => candidate.id)).toEqual(['carried']);
    expect(owners()).toEqual([]);
    // A carrier can cross the admission boundary while the listener stays put.
    state.world.upsert('items', { ...carried, x: 1 });
    await registry.refreshAudio();
    expect(owners()).toEqual(['carried']);
    state.world.upsert('items', { ...carried, carrierId: null });
    await registry.refreshAudio(true);
    expect(owners()).toEqual([]);

    state.player.identify('self');
    state.world.upsert('items', { ...carried, carrierId: 'self' });
    await registry.refreshAudio(true);
    expect(Array.from(emitter.mock.lastCall![0], candidate => candidate.id)).toEqual(['carried']);
    state.world.replaceSnapshot({ items: [item('replacement', 'widget', { emitSound: '/replacement.ogg' })] }, 'restore');
    await registry.refreshAudio(true);
    expect(Array.from(emitter.mock.lastCall![0], candidate => candidate.id)).toEqual(['replacement']);
    expect(owners()).toEqual(['replacement']);
    state.world.clear();
    expect(owners()).toEqual([]);
  } finally {
    emitter.mockRestore();
    registry.resetWorld();
  }
});

it('retains an off-range delay across candidate passes and retires it when its item is removed', async () => {
  const { audio, elements } = installMedia();
  const { state, registry } = setupItemAudio(audio);
  const emitter = item('delayed', 'widget', { emitSound: '/delayed.ogg', emitInitialDelay: 5 });
  const distant = { ...listener, x: 100 };
  state.world.upsert('items', emitter);
  await registry.refreshAudio();
  expect(elements[0].play).not.toHaveBeenCalled();
  await registry.refreshAudio(false, distant);
  await vi.advanceTimersByTimeAsync(3000);
  await registry.refreshAudio(false, distant);
  await vi.advanceTimersByTimeAsync(3000);
  await registry.refreshAudio(false, listener);
  expect(elements[1].play).toHaveBeenCalledOnce();

  await registry.refreshAudio(false, distant);
  state.world.remove('items', 'delayed');
  state.world.upsert('items', emitter);
  await registry.refreshAudio(false, listener);
  expect(elements[2].play).not.toHaveBeenCalled();
  registry.resetWorld();
});

function installOscillators() {
  const oscillators: Array<Node & { start: () => void; stop: () => void }> = [];
  const create = vi.fn(() => {
    const oscillator = Object.assign(new Node(context, 'oscillator'), { detune: parameter(), start: vi.fn(), stop: vi.fn() });
    oscillators.push(oscillator);
    return oscillator;
  });
  Object.assign(context, { createOscillator: create });
  vi.stubGlobal('window', { setTimeout, clearTimeout, location: { origin: 'https://grid.example' } });
  return { oscillators, create };
}

it('keeps actual emitter, radio and piano playback through the same environment and a listener crossing', async () => {
  const { audio, elements, sources } = installMedia();
  const { oscillators } = installOscillators();
  const emit = item('speaker', 'widget', { emitSound: '/speaker.ogg' });
  const station = item('radio', 'radio_station', { emitSound: 'https://audio.example/live' });
  const emitters = new ItemEmitRuntime(audio, url => url, spatialConfig);
  const radio = new RadioStationRuntime(audio, spatialConfig);
  const piano = new PianoSynth();
  const pianoPosition = { ...listener, x: 1, acousticAnchorId: itemAudioId('piano') };
  let listenerProfile = profiles.get('region:source');
  const anchors = new Set([emit.id, station.id, 'piano'].map(id => itemAudioId(id)));
  configureSourceEnvironments(identity => anchors.has(identity.acousticAnchorId ?? '')
    ? { source: profiles.get('region:source'), listener: listenerProfile } : {});
  const update = (position: typeof listener) => {
    emitters.updateSpatialAudio(new Map([[emit.id, emit]]), position);
    radio.updateSpatialAudio(new Map([[station.id, station]]), position);
    piano.updateSpatialAudio(position, () => ({ gain: 1, lowpassHz: 20_000 }));
  };
  await emitters.sync([emit], listener);
  await radio.sync([station], listener);
  piano.noteOn('key', 'piano', 60, 'piano', 'poly', 10, 40, 30, 50,
    { audioCtx: context.audio(), destination: context.destination as unknown as AudioNode },
    { ...pianoPosition, range: 15, getPosition: () => pianoPosition });
  update(listener);
  const inputNodes = [...sources, oscillators[0]];
  expect(inputNodes).toHaveLength(3);
  const cutoff = (level: number) => 7800 - 7750 * level / 100;
  for (const input of inputNodes) {
    const filters = path(input, context.destination)!.filter(node => node.kind === 'filter');
    expect(filters.filter(filter => filter.frequency.value === cutoff(25))).toHaveLength(1);
    expect(filters.some(filter => filter.frequency.value === cutoff(75))).toBe(false);
  }

  listenerProfile = profiles.get('region:listener');
  const synthNodeCount = oscillators.length;
  update({ ...listener, x: 2 });
  await vi.advanceTimersByTimeAsync(400);
  for (const input of inputNodes) {
    const route = path(input, context.destination)!;
    const sourceFilter = route.findIndex(node => node.frequency.value === cutoff(25));
    const panner = route.findIndex(node => node.kind === 'panner');
    expect(sourceFilter).toBeGreaterThanOrEqual(0);
    expect(panner).toBeGreaterThan(sourceFilter);
    expect(route.findIndex(node => node.frequency.value === cutoff(75))).toBeGreaterThan(panner);
  }
  expect(oscillators).toHaveLength(synthNodeCount);
  expect(elements).toHaveLength(2);
  expect(elements.every(element => element.play.mock.calls.length === 1)).toBe(true);
});

function car(id: string): Elevator {
  return { id, name: id, landingStopId: 'low', stops: [{ id: 'low', x: 1, y: 0, z: 0 }, { id: 'high', x: 1, y: 0, z: 40 }],
    emitSound: '', emitVolume: 100, emitRange: 15, emitSoundSpeed: 50, emitSoundTempo: 50, emitInitialDelay: 0,
    emitLoopDelay: 0, emitEffects: [], directional: false, facing: 0 };
}

function elevatorAudio(audio: AudioEngine, cars: Elevator[]): ElevatorAudio {
  const elevators = new Map(cars.map(entry => [entry.id, entry]));
  return new ElevatorAudio({ audio, resolveSoundUrl: url => url, librarySoundUrl: url => url,
    acousticMix: () => ({ gain: 1, lowpassHz: 20_000 }), elevators: () => elevators, occupiedElevatorId: () => null });
}

it.each(['emitter', 'elevator'] as const)('releases a failed %s adapter and attaches its next sibling', async kind => {
  const { audio, elements, sources } = installMedia();
  const failed = item('failed', 'widget', { emitSound: '/sample.ogg' });
  const ready = { ...failed, id: 'ready' };
  vi.spyOn(context, 'createPanner').mockImplementationOnce(() => { throw new Error('Panner unavailable'); });
  if (kind === 'emitter') await new ItemEmitRuntime(audio, url => url, spatialConfig).sync([failed, ready], listener);
  else await elevatorAudio(audio, [car('failed'), car('ready')]).sync(listener);
  expect(elements[0].pause).toHaveBeenCalledOnce();
  expect(sources[0].connections.size).toBe(0);
  expect(path(sources[1], context.destination)).toBeDefined();
  expect([...sourceRegistry(context.audio()).sources.values()].map(source => source.ownerId)).toEqual(['ready']);
});

it('abandons elevator playback when the item layer closes during context startup', async () => {
  const { audio, elements } = installMedia();
  Object.assign(audio, { audioCtx: null });
  let finishContext = () => {};
  vi.mocked(audio.ensureContext).mockImplementationOnce(() => new Promise<void>(resolve => { finishContext = resolve; }));
  const runtime = elevatorAudio(audio, [car('cab')]);
  const pending = runtime.sync(listener);
  runtime.setLayerEnabled(false);
  Object.assign(audio, { audioCtx: context });
  finishContext();
  await pending;
  expect(elements).toHaveLength(0);
  runtime.setLayerEnabled(true);
  await runtime.sync(listener);
  expect(elements).toHaveLength(1);
  // Elevators are world structures, muted with the World layer.
  expect([...sourceRegistry(context.audio()).sources.values()].map(source => source.layer)).toEqual(['world']);
});

it('rolls back a failed radio channel and effect path while retaining its shared station', async () => {
  const { audio, elements, sources } = installMedia();
  Object.assign(context, {
    createChannelSplitter: () => new Node(context, 'splitter'),
    createChannelMerger: () => new Node(context, 'merger'),
  });
  const radio = new RadioStationRuntime(audio, spatialConfig);
  const station = item('radio', 'radio_station', { emitSound: 'https://audio.example/live' });
  const broken = { ...station, id: 'twin', params: { ...station.params, mediaChannel: 'mono',
    emitEffects: [{ effect: 'delay', value: 50, amount: 50, bypass: false }] } };
  await radio.sync([station], listener);
  const input = sources[0];
  const edges = [...input.connections];
  vi.spyOn(context, 'createDelay').mockImplementationOnce(() => { throw new Error('Delay unavailable'); });
  await radio.sync([station, broken], listener);
  expect([...input.connections]).toEqual(edges);
  expect(elements[0].pause).not.toHaveBeenCalled();
  expect([...sourceRegistry(context.audio()).sources.values()].map(source => source.ownerId)).toEqual(['radio']);
  expect(context.nodes.filter(node => ['splitter', 'merger'].includes(node.kind)).every(node => node.disconnect.mock.calls.length === 1)).toBe(true);
  await radio.sync([station, broken], listener);
  expect(input.connections.size).toBe(2);
  expect(elements).toHaveLength(1);
});

it('detaches only the failed ambiance effect route from its shared media', () => {
  const { audio, sources, elements } = installMedia();
  const runtime = new AmbianceRuntime(audio, () => ({ gain: 1, lowpassHz: 20_000 }),
    () => ({ id: 'water', title: 'Water', url: '/water.ogg', kind: 'recording' }));
  const region: AmbianceRegion = { id: 'water', name: 'Water', soundId: 'water',
    startX: 0, startY: 0, endX: 1, endY: 1, startZ: 0, endZ: 0, fadeDistance: 5, volume: 50 };
  runtime.update([region], listener, true);
  const input = sources[0];
  const edges = [...input.connections];
  vi.spyOn(context, 'createDelay').mockImplementationOnce(() => { throw new Error('Delay unavailable'); });
  runtime.update([region, { ...region, id: 'broken', effects: [{ effect: 'delay', value: 20, amount: 50, bypass: false }] }], listener, true);
  expect([...input.connections]).toEqual(edges);
  expect(elements[0].pause).not.toHaveBeenCalled();
  expect([...sourceRegistry(context.audio()).sources.values()].map(source => source.ownerId)).toEqual(['water']);
});

it.each(['piano', 'drum_kit'] as const)('cleans up a partial %s build after a node cleanup throws and preserves a sibling', instrument => {
  const { oscillators, create } = installOscillators();
  const report = vi.spyOn(audioDiagnostics, 'report').mockImplementation(() => {});
  const piano = new PianoSynth();
  const position = { ...listener, acousticAnchorId: itemAudioId('piano') };
  const build = (key: string, instrument: 'piano' | 'drum_kit', midi: number) => piano.noteOn(
    key, 'piano', midi, instrument, 'poly', 10, 40, 30, 50,
    { audioCtx: context.audio(), destination: context.destination as unknown as AudioNode },
    { ...position, range: 15, getPosition: () => position },
  );
  build('sibling', 'piano', 60);
  const siblingNode = oscillators[0];
  const allocatedCount = context.nodes.length;
  const fail = () => { throw new Error('Synth source unavailable'); };
  const originalOscillator = create.getMockImplementation()!;
  create.mockImplementationOnce(() => {
    const oscillator = originalOscillator();
    oscillator.disconnect.mockImplementationOnce(() => { throw new Error('Oscillator cleanup failed'); });
    return oscillator;
  });
  if (instrument === 'drum_kit') Object.assign(context, { createBufferSource: fail });
  else create.mockImplementationOnce(fail);
  build('failed', instrument, 30);
  expect(path(siblingNode, context.destination)).toBeDefined();
  expect([...sourceRegistry(context.audio()).sources.values()].map(source => source.ownerId)).toEqual(['piano']);
  expect(context.nodes.slice(allocatedCount).every(node => node.disconnect.mock.calls.length >= 1)).toBe(true);
  expect(report.mock.calls.map(([event]) => event.detail)).toEqual([
    'Error: Oscillator cleanup failed', 'Error: Synth source unavailable',
  ]);
  piano.noteOff('sibling');
  vi.runAllTimers();
  expect(sourceRegistry(context.audio()).sources.size).toBe(0);
  report.mockRestore();
});

it('orders source effects, source environment, transmission, spatialization, listener environment and output', () => {
  configureSourceEnvironments(() => ({ source: profiles.get('region:source'), listener: profiles.get('region:listener') }));
  const output = renderer('one');
  const specific = context.createBiquadFilter();
  specific.connect(sourceRendererInput(output.gain) as unknown as Node);
  transmit(output);
  const route = path(specific, context.destination)!;
  const filters = route.filter(node => node.kind === 'filter');
  expect(filters).toHaveLength(4);
  expect(filters[0]).toBe(specific);
  expect(filters[2]).toBe(output.occlusionFilter);
  expect(route.indexOf(output.panner as unknown as Node)).toBeGreaterThan(route.indexOf(filters[2]));
  expect(route.indexOf(filters[3])).toBeGreaterThan(route.indexOf(output.panner as unknown as Node));
  expect(output.gain.gain.value).toBeCloseTo(0.2);
});

it('applies a shared environment once and shares listener graphs without crossing transmission routes', () => {
  configureSourceEnvironments(source => ({ source: source.id === 'same' ? profiles.get('region:listener') : undefined, listener: profiles.get('region:listener') }));
  const first = renderer('first'); const second = renderer('second'); const same = renderer('same');
  transmit(first); transmit(second); transmit(same);
  expect(environmentBusPool(context.audio()).size).toBe(1);
  expect(path(sourceRendererInput(first.gain) as unknown as Node, second.gain as unknown as Node)).toBeUndefined();
  expect(path(sourceRendererInput(same.gain) as unknown as Node, context.destination)!.filter(node => node.kind === 'filter')).toHaveLength(2);
  disconnectSourceRenderer(first);
  vi.advanceTimersByTime(1000);
  expect(environmentBusPool(context.audio()).size).toBe(1);
  expect(path(sourceRendererInput(second.gain) as unknown as Node, context.destination)).toBeDefined();
});

it('partitions distance effects by stable acoustic anchor and updates distance without allocating graphs', () => {
  profiles.set('region', 'listener', [{ effect: 'delay', value: 20, amount: 50, bypass: false }]);
  configureSourceEnvironments(() => ({ listener: profiles.get('region:listener') }));
  const first = renderer('first', 'anchor-a'); const sibling = renderer('sibling', 'anchor-a'); const other = renderer('other', 'anchor-b');
  transmit(first); transmit(sibling); transmit(other);
  expect(environmentBusPool(context.audio()).size).toBe(2);
  const count = context.nodes.length;
  transmit(first, 50);
  expect(context.nodes).toHaveLength(count);
  expect(context.nodes.filter(node => node.kind === 'delay').some(node => node.delayTime.setTargetAtTime.mock.calls.length)).toBe(true);
});

it('crossfades whole routes on boundary/profile changes, retains playback input and retires old graphs', () => {
  let same = true;
  configureSourceEnvironments(() => ({ source: profiles.get('region:source'), listener: profiles.get(same ? 'region:source' : 'region:listener') }));
  const output = renderer('one'); const input = sourceRendererInput(output.gain) as unknown as Node;
  transmit(output);
  expect(input.connections.size).toBe(1);
  same = false; transmit(output);
  expect(input.connections.size).toBe(2);
  const retiring = [...input.connections][0];
  vi.advanceTimersByTime(400);
  expect(input.connections.size).toBe(1);
  expect(retiring.connections.size).toBe(0);
  profiles.set('region', 'source', [{ effect: 'low_pass', value: 90, amount: 50, bypass: false }]);
  transmit(output);
  expect(input.connections.size).toBe(2);
  disconnectSourceRenderer(output);
  vi.advanceTimersByTime(1000);
  expect(environmentBusPool(context.audio()).size).toBe(0);
  expect(input.connections.size).toBe(0);
});

it('mutes shared environmental tails at the final layer output', () => {
  let enabled = true;
  configureSourceOutputLayers(() => enabled);
  configureSourceEnvironments(() => ({ listener: profiles.get('region:listener') }));
  const output = renderer('one'); transmit(output);
  const route = path(sourceRendererInput(output.gain) as unknown as Node, context.destination)!;
  const final = route[route.length - 2];
  enabled = false; refreshSourceOutputLayers();
  expect(final.gain.value).toBe(0);
  expect(output.gain.gain.value).toBeCloseTo(0.2);
});

it('keeps an item-owned one-shot on the world output layer', async () => {
  let worldEnabled = true;
  configureSourceOutputLayers(layer => layer === 'world' && worldEnabled);
  configureSourceEnvironments(() => ({ listener: profiles.get('region:listener') }));
  const source = Object.assign(new Node(context, 'buffer'), { start: vi.fn(), stop: vi.fn(), onended: null as (() => void) | null });
  Object.assign(context, { createBufferSource: () => source });
  const audio = new AudioEngine();
  vi.spyOn(audio, 'ensureContext').mockResolvedValue();
  Object.assign(audio, { audioCtx: context, sfxGainNode: context.destination, getSampleBuffer: async () => ({}) });
  const listener = { x: 0, y: 0, z: 0, acousticZoneId: 'floor:0' };
  const playback = audio.playOwnedSpatialSample('/clock.ogg', { ...listener, x: 1, itemId: 'clock', acousticAnchorId: 'sound:clock' },
    listener, 1, 12, new AbortController().signal);
  await vi.waitFor(() => expect(source.start).toHaveBeenCalledOnce());
  const route = path(source, context.destination)!;
  const layer = route[route.length - 2];
  expect(layer.gain.value).toBe(1);
  worldEnabled = false;
  refreshSourceOutputLayers();
  expect(layer.gain.value).toBe(0);
  source.onended!();
  expect(await playback).toBe(true);
});

it.each(['source', 'listener'] as const)('retains a natural buffer through its %s delay and retires it afterward', async route => {
  profiles.set('region', route, [{ effect: 'delay', value: 50, amount: 0, bypass: false }]);
  configureSourceEnvironments(() => ({ [route]: profiles.get(`region:${route}`) }));
  const source = Object.assign(new Node(context, 'buffer'), { start: vi.fn(), stop: vi.fn(), onended: null as (() => void) | null });
  Object.assign(context, { createBufferSource: () => source });
  const audio = new AudioEngine(); vi.spyOn(audio, 'ensureContext').mockResolvedValue();
  Object.assign(audio, { audioCtx: context, sfxGainNode: context.destination, getSampleBuffer: async () => ({ duration: .2 }) });
  const done = audio.playOwnedSpatialSample('/step.ogg', { ...listener, acousticAnchorId: 'sound:step' }, listener, 1, 20, new AbortController().signal);
  await vi.waitFor(() => expect(source.start).toHaveBeenCalledOnce());
  context.currentTime = .2; source.onended!();
  expect(sourceRegistry(context.audio()).sources.size).toBe(1);
  expect(context.nodes.some(node => node.kind === 'delay' && node.connections.size > 0)).toBe(true);
  context.currentTime = .72; await vi.advanceTimersByTimeAsync(520);
  await done;
  expect(sourceRegistry(context.audio()).sources.size).toBe(0);
  expect(environmentBusPool(context.audio()).size).toBe(0);
});

it('retires a cancelled buffer bus independently of a same-profile sibling', async () => {
  profiles.set('region', 'listener', [{ effect: 'delay', value: 50, amount: 0, bypass: false }]);
  configureSourceEnvironments(() => ({ listener: profiles.get('region:listener') }));
  const sources: Array<Node & { onended: (() => void) | null }> = [];
  Object.assign(context, { createBufferSource: () => {
    const node = Object.assign(new Node(context, 'buffer'), { start: vi.fn(), stop: vi.fn(), onended: null as (() => void) | null });
    sources.push(node); return node;
  } });
  const audio = new AudioEngine(); vi.spyOn(audio, 'ensureContext').mockResolvedValue();
  Object.assign(audio, { audioCtx: context, sfxGainNode: context.destination, getSampleBuffer: async () => ({ duration: .2 }) });
  const first = await audio.startOwnedSpatialSample('/first.ogg', { ...listener, acousticAnchorId: 'sound:first' }, () => listener, 1, 20, new AbortController().signal);
  const sibling = await audio.startOwnedSpatialSample('/other.ogg', { ...listener, acousticAnchorId: 'sound:other' }, () => listener, 1, 20, new AbortController().signal);
  expect(environmentBusPool(context.audio()).size).toBe(2);
  context.currentTime = .2; sources.forEach(node => node.onended!());
  first!.stop(); await first!.finished;
  expect(environmentBusPool(context.audio()).size).toBe(1);
  expect(sourceRegistry(context.audio()).sources.size).toBe(1);
  context.currentTime = .72; await vi.advanceTimersByTimeAsync(520);
  await sibling!.finished;
  expect(environmentBusPool(context.audio()).size).toBe(0);
});

it('world mute retires centered tails and pending decodes while retaining protected feedback', async () => {
  profiles.set('region', 'listener', [{ effect: 'delay', value: 50, amount: 0, bypass: false }]);
  configureSourceEnvironments(() => ({ listener: profiles.get('region:listener') }));
  const sources: Node[] = [];
  Object.assign(context, { createBufferSource: () => {
    const node = Object.assign(new Node(context, 'buffer'), { start: vi.fn(), stop: vi.fn(), onended: null });
    sources.push(node); return node;
  } });
  const audio = new AudioEngine(); vi.spyOn(audio, 'ensureContext').mockResolvedValue();
  Object.assign(audio, { audioCtx: context, sfxGainNode: context.destination, getSampleBuffer: async () => ({ duration: .2 }) });
  await audio.playLocalWorldSample('/ordinary.ogg', 1, {});
  let decode!: (value: AudioBuffer) => void;
  Object.assign(audio, { getSampleBuffer: () => new Promise<AudioBuffer>(resolve => { decode = resolve; }) });
  const pending = audio.playLocalWorldSample('/pending.ogg', 1, {});
  await Promise.resolve(); await Promise.resolve();
  audio.cleanupLocalWorldSamples();
  decode({ duration: .2 } as AudioBuffer); await pending;
  expect(sourceRegistry(context.audio()).sources.size).toBe(0);
  expect(sources).toHaveLength(1);
  Object.assign(audio, { getSampleBuffer: async () => ({ duration: .2 }) });
  await audio.playLocalWorldSample('/feedback.ogg', 1, {}, true);
  audio.cleanupLocalWorldSamples();
  expect([...sourceRegistry(context.audio()).sources.values()].map(source => source.layer)).toEqual(['local-feedback']);
  audio.cleanupLocalWorldAudio();
  expect(sourceRegistry(context.audio()).sources.size).toBe(0);
  expect(environmentBusPool(context.audio()).size).toBe(0);
});

it('keeps the local teleport loop audible while the world toggle stops the centered travelator', async () => {
  let worldEnabled = false;
  configureSourceOutputLayers(layer => layer !== 'world' || worldEnabled);
  configureSourceEnvironments(identity => identity.environmentMode === 'listener' ? { source: profiles.get('region:listener') } : {});
  const createBufferSource = vi.fn(() => Object.assign(new Node(context, 'buffer'), { start: vi.fn(), stop: vi.fn() }));
  Object.assign(context, { createBufferSource });
  const audio = new AudioEngine();
  vi.spyOn(audio, 'ensureContext').mockResolvedValue();
  Object.assign(audio, { audioCtx: context, sfxGainNode: context.destination, getSampleBuffer: async () => ({}) });
  const travelator = new TravelatorPresentation({ position: () => ({ ridingTravelatorId: 'belt' }),
    startLoop: () => audio.startLoopingSample('/belt.ogg') });
  travelator.observe(worldEnabled);
  const stopTeleport = await audio.startLoopingSample('/teleport.ogg', 1, { localFeedback: true });
  expect(createBufferSource).toHaveBeenCalledOnce();
  const teleport = createBufferSource.mock.results[0].value;
  const teleportPath = path(teleport, context.destination)!;
  expect(teleportPath.filter(node => node.kind === 'filter')).toHaveLength(2);
  expect(teleportPath.at(-2)?.gain.value).toBe(1);

  worldEnabled = true;
  refreshSourceOutputLayers();
  travelator.observe(worldEnabled);
  await vi.waitFor(() => expect(createBufferSource).toHaveBeenCalledTimes(2));
  const slide = createBufferSource.mock.results[1].value;
  expect(path(slide, context.destination)?.at(-2)?.gain.value).toBe(1);
  worldEnabled = false;
  refreshSourceOutputLayers();
  travelator.observe(worldEnabled);
  await vi.waitFor(() => expect(slide.stop).toHaveBeenCalledOnce());
  expect(teleportPath.at(-2)?.gain.value).toBe(1);
  expect(teleport.stop).not.toHaveBeenCalled();
  stopTeleport?.();
});

it('keeps local piano audible when the same instrument’s remote route is muted', () => {
  configureSourceOutputLayers(layer => layer !== 'item');
  const createOscillator = vi.fn(() => Object.assign(new Node(context, 'oscillator'),
    { detune: parameter(), start: vi.fn(), stop: vi.fn() }));
  Object.assign(context, { createOscillator });
  const piano = new PianoSynth();
  const position = { x: 1, y: 0, z: 0, acousticZoneId: 'floor:0', acousticAnchorId: 'item:piano:instrument' };
  const play = (key: string, localFeedback: boolean) => piano.noteOn(key, 'piano', 60, 'piano', 'poly', 10, 40, 30, 50,
    { audioCtx: context.audio(), destination: context.destination as unknown as AudioNode },
    { ...position, range: 15, getPosition: () => position, localFeedback });
  play('local', true);
  const local = createOscillator.mock.results[0].value;
  const remoteIndex = createOscillator.mock.results.length;
  play('remote', false);
  const remote = createOscillator.mock.results[remoteIndex].value;
  expect(path(local, context.destination)?.at(-2)?.gain.value).toBe(1);
  expect(path(remote, context.destination)?.at(-2)?.gain.value).toBe(0);
});

it('holds one compatible source route until every independent playback owner releases it', () => {
  const pool = new SharedSourceRoutes();
  const acquire = (anchor: string, policy = true) => pool.acquire(context.audio(), context.destination as unknown as AudioNode, 'owner', anchor, [50, policy]);
  const first = acquire('instrument'); const held = acquire('instrument'); const local = acquire('instrument', false); const other = acquire('other');
  expect(first.renderer).toBe(held.renderer);
  expect(local.renderer).not.toBe(first.renderer); expect(other.renderer).not.toBe(first.renderer);
  const stopFirst = vi.fn(first.release); const stopHeld = vi.fn(held.release);
  first.own(stopFirst); held.own(stopHeld); local.own(local.release); other.own(other.release);
  first.release();
  expect(sourceRegistry(context.audio()).sources.size).toBe(3);
  sourceRegistry(context.audio()).releaseOwner('owner');
  expect(stopFirst).not.toHaveBeenCalled(); expect(stopHeld).toHaveBeenCalledOnce();
  expect(sourceRegistry(context.audio()).sources.size).toBe(0);
});

it('updates an ongoing actor-local cue from listener context-only deltas, then releases every owned graph', async () => {
  const source = Object.assign(new Node(context, 'buffer'), { start: vi.fn(), stop: vi.fn(), onended: null as (() => void) | null });
  Object.assign(context, { createBufferSource: () => source });
  const audio = new AudioEngine();
  vi.spyOn(audio, 'ensureContext').mockResolvedValue();
  Object.assign(audio, { audioCtx: context, sfxGainNode: context.destination, getSampleBuffer: async () => ({}) });
  const store = new WorldAcousticStore(() => 0);
  configureSourceEnvironments(identity => ({ source: profiles.get(identity.environmentSelection?.sourceEnvironmentId), listener: profiles.get(store.listenerEnvironmentId) }));
  await audio.playLocalWorldSample('/landing.ogg', 0.4, { sourceEnvironmentId: 'region:source' }, true);
  expect(source.start).toHaveBeenCalledOnce();
  const registered = [...sourceRegistry(context.audio()).sources.values()];
  expect(registered[0].layer).toBe('local-feedback');
  const initial = context.nodes.length;
  store.apply({ type: 'world_acoustics', reset: false, upserts: [], removedIds: [], listenerContext: { environmentId: 'region:listener' } });
  audio.updateSpatialSamples({ x: 0, y: 0, z: 0, acousticZoneId: 'floor:0' });
  expect(environmentBusPool(context.audio()).size).toBe(1);
  expect(context.nodes.length).toBeGreaterThan(initial);
  store.apply({ type: 'world_acoustics', reset: false, upserts: [], removedIds: [], listenerContext: {} });
  audio.updateSpatialSamples({ x: 0, y: 0, z: 0, acousticZoneId: 'floor:0' });
  vi.advanceTimersByTime(1000);
  expect(environmentBusPool(context.audio()).size).toBe(0);
  expect(source.start).toHaveBeenCalledOnce();
  source.onended!();
  expect(sourceRegistry(context.audio()).sources.size).toBe(0);
  const count = context.nodes.length;
  audio.updateSpatialSamples({ x: 10, y: 0, z: 0, acousticZoneId: 'floor:0' });
  expect(context.nodes).toHaveLength(count);
});

it('retains the current route and rolls back partial nodes if a replacement factory fails', () => {
  configureSourceEnvironments(() => ({ listener: profiles.get('region:listener') }));
  const output = renderer('one'); transmit(output);
  const input = sourceRendererInput(output.gain) as unknown as Node;
  const previous = path(input, context.destination);
  profiles.set('region', 'listener', [{ effect: 'low_pass', value: 30, amount: 50, bypass: false }]);
  const count = context.nodes.length;
  const factory = vi.spyOn(context, 'createBiquadFilter').mockImplementationOnce(() => { throw new Error('Unavailable'); });
  expect(() => transmit(output)).toThrow('Unavailable');
  expect(context.nodes[count].disconnect).toHaveBeenCalledOnce();
  expect(path(input, context.destination)).toEqual(previous);
  factory.mockRestore();
  transmit(output);
  expect(input.connections.size).toBe(2);
});

it('places each voice listen volume and mute after its environmental effects', async () => {
  const audio = new AudioEngine();
  const media = new Node(context, 'media');
  Object.assign(context, { createMediaStreamSource: () => media });
  vi.spyOn(audio, 'ensureContext').mockResolvedValue();
  Object.assign(audio, { audioCtx: context, worldGainNode: context.destination });
  vi.stubGlobal('Audio', class { play = async () => {}; pause = vi.fn(); remove = vi.fn(); });
  vi.stubGlobal('document', { body: { appendChild: vi.fn() } });
  configureSourceEnvironments(() => ({ listener: profiles.get('region:listener') }));
  const peer: SpatialPeerRuntime = { id: 'speaker', nickname: 'Speaker', x: 1, y: 0, z: 0, acousticGain: 1, listenGain: 0.7 };
  await audio.attachRemoteStream(peer, {} as MediaStream);
  audio.updateSpatialAudio([peer], { x: 0, y: 0, z: 0 });
  const route = path(media, context.destination)!;
  const preference = peer.preferenceGain as unknown as Node;
  const listenerFilter = route.filter(node => node.kind === 'filter').at(-1)!;
  expect(route.indexOf(preference)).toBeGreaterThan(route.indexOf(listenerFilter));
  expect(preference.gain.value).toBe(0.7);
  peer.voiceMuted = true;
  audio.updateSpatialAudio([peer], { x: 0, y: 0, z: 0 });
  expect(preference.gain.value).toBe(0);
  peer.voiceMuted = false; peer.listenGain = 0.3;
  audio.updateSpatialAudio([peer], { x: 0, y: 0, z: 0 });
  expect(preference.gain.value).toBe(0.3);
  sourceRegistry(context.audio()).releaseOwner('speaker');
  expect(preference.disconnect).toHaveBeenCalledOnce();
  expect(sourceRegistry(context.audio()).sources.size).toBe(0);
});

it('clears a partially attached stream and accepts a replacement for the same voice owner', async () => {
  const audio = new AudioEngine();
  const failed = new Node(context, 'media');
  failed.connect.mockImplementationOnce(() => { throw new Error('Track could not connect'); });
  const replacement = new Node(context, 'media');
  Object.assign(context, { createMediaStreamSource: vi.fn(() => replacement).mockReturnValueOnce(failed) });
  vi.spyOn(audio, 'ensureContext').mockResolvedValue();
  Object.assign(audio, { audioCtx: context, worldGainNode: context.destination });
  const element = { play: async () => {}, pause: vi.fn(), remove: vi.fn(), srcObject: null };
  vi.stubGlobal('Audio', class { constructor() { return element; } });
  vi.stubGlobal('document', { body: { appendChild: vi.fn() } });
  const peer: SpatialPeerRuntime = { id: 'speaker', nickname: 'Speaker', x: 1, y: 0, z: 0 };
  await audio.attachRemoteStream(peer, {} as MediaStream);
  expect(element.srcObject).toBeNull();
  expect(element.pause).toHaveBeenCalledOnce();
  expect(element.remove).toHaveBeenCalledOnce();
  expect(failed.disconnect).toHaveBeenCalledOnce();
  expect(peer.gain).toBeUndefined();
  expect(sourceRegistry(context.audio()).sources.size).toBe(0);

  await audio.attachRemoteStream(peer, {} as MediaStream);
  expect(path(replacement, context.destination)).toBeDefined();
  sourceRegistry(context.audio()).releaseOwner('speaker');
  expect(replacement.disconnect).toHaveBeenCalledOnce();
  expect(peer.audioElement).toBeUndefined();
});

it('renders local spatial discovery in the listener environment and keeps a UI blip dry', () => {
  const audio = new AudioEngine();
  const oscillators: Node[] = [];
  Object.assign(context, { createOscillator: () => {
    const oscillator = Object.assign(new Node(context, 'oscillator'), { start: vi.fn(), stop: vi.fn() });
    oscillators.push(oscillator);
    return oscillator;
  } });
  Object.assign(audio, { audioCtx: context, sfxGainNode: context.destination });
  configureSourceEnvironments(identity => identity.environmentMode === 'navigation'
    ? { source: profiles.get('region:listener'), listener: profiles.get('region:listener') } : {});
  audio.sfxTileDiscoveryPing(false, [{ dx: 1, dy: 0, dz: 0 }]);
  audio.sfxUiBlip();
  const [discovery, blip] = oscillators.map(oscillator => path(oscillator, context.destination)!);
  expect(discovery.filter(node => node.kind === 'filter')).toHaveLength(2);
  expect(discovery.filter(node => node.kind === 'panner')).toHaveLength(1);
  expect(blip.some(node => node.kind === 'filter' || node.kind === 'panner')).toBe(false);
  audio.cleanupLocalWorldAudio();
  expect(path(oscillators[0], context.destination)).toBeUndefined();
});


it('releases both completed and partially constructed effects when a multi-stage factory fails', () => {
  const input = context.createGain();
  const existingRoute = context.createGain();
  input.connect(existingRoute);
  const start = context.nodes.length;
  const createGain = context.createGain;
  let calls = 0;
  vi.spyOn(context, 'createGain').mockImplementation(() => {
    if (++calls === 2) throw new Error('Gain budget');
    return createGain();
  });
  expect(() => connectEffectStages(context.audio(), input as unknown as AudioNode, context.destination as unknown as AudioNode, [
    { effect: 'low_pass', value: 25, amount: 50, bypass: false },
    { effect: 'echo', value: 25, amount: 50, bypass: false },
  ])).toThrow('Gain budget');
  expect(context.nodes.slice(start)).toHaveLength(3);
  expect(context.nodes.slice(start).every(node => node.disconnect.mock.calls.length === 1)).toBe(true);
  expect([...input.connections]).toEqual([existingRoute]);
});

it('continues sibling cleanup after a shared playback owner throws, and discards the failed route', () => {
  const pool = new SharedSourceRoutes();
  const acquire = () => pool.acquire(context.audio(), context.destination as unknown as AudioNode, 'owner', 'instrument', [50, true]);
  const failed = acquire(); const sibling = acquire();
  const stopSibling = vi.fn(sibling.release);
  failed.own(() => { throw new Error('Bad adapter cleanup'); });
  sibling.own(stopSibling);
  sourceRegistry(context.audio()).releaseOwner('owner');
  expect(stopSibling).toHaveBeenCalledOnce();
  expect(sourceRegistry(context.audio()).sources.size).toBe(0);
  failed.release();
  const replacement = acquire(); replacement.own(replacement.release);
  expect(replacement.renderer).not.toBe(failed.renderer);
});

it('restores the original dry route when initial environmental effect construction fails', () => {
  profiles.set('region', 'listener', [{ effect: 'delay', value: 20, amount: 50, bypass: false }]);
  configureSourceEnvironments(() => ({ listener: profiles.get('region:listener') }));
  const output = renderer('one');
  const input = sourceRendererInput(output.gain) as unknown as Node;
  const original = path(input, context.destination);
  const count = context.nodes.length;
  const createDelay = vi.spyOn(context, 'createDelay').mockImplementationOnce(() => { throw new Error('Delay budget'); });
  expect(() => transmit(output)).toThrow('Delay budget');
  expect(path(input, context.destination)).toEqual(original);
  expect(context.nodes.slice(count).every(node => node.disconnect.mock.calls.length === 1)).toBe(true);
  expect(environmentBusPool(context.audio()).size).toBe(0);
  createDelay.mockRestore(); transmit(output);
  expect(path(input, context.destination)!.some(node => node.kind === 'delay')).toBe(true);
});

it.each([
  [2, 'output gain'],
  [3, 'playback input'],
])('rolls back all nodes when gain %d (%s) fails to connect', (failedGain, _label) => {
  const original = context.createGain;
  let calls = 0;
  vi.spyOn(context, 'createGain').mockImplementation(() => {
    const node = original();
    if (++calls === failedGain) node.connect.mockImplementationOnce(() => { throw new Error('Output unavailable'); });
    return node;
  });
  expect(() => renderer('failed')).toThrow('Output unavailable');
  vi.advanceTimersByTime(1000);
  expect(context.nodes.slice(1).every(node => node.disconnect.mock.calls.length === 1)).toBe(true);
  expect(sourceRegistry(context.audio()).sources.size).toBe(0);
});
