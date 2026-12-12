import { createMediaAdapter, type MediaAdapter } from '../audio/mediaAdapter';
import type { AudioEngine } from '../audio/audioEngine';
import { ownSourceRenderer, renderSource, createSourceRenderer, disconnectSourceRenderer, sourceRendererInput } from '../audio/sourceRenderer';
import { audioDiagnostics } from '../audio/diagnostics';
import { withAudioResources } from '../audio/audioResources';
import { resolveSpatialMix } from '../audio/spatial';
import { normalizeAcousticMix, type AcousticMix } from '../audio/acoustics';
import { playbackRange } from '../audio/worldItemPosition';
import { ItemEmitRuntime } from '../audio/itemEmitRuntime';
import type { Elevator, WorldItem } from '../state/gameState';

type Listener = { x: number; y: number; z: number };
type EmitterRole = 'emit' | 'outsideEmit';

type CabinOutput = {
  adapter: MediaAdapter;
  element: HTMLAudioElement;
  gain: GainNode;
  occlusionFilter: BiquadFilterNode;
  panner: PannerNode;
  onLoadedMetadata: () => void;
  onCanPlay: () => void;
  ready: boolean;
};

const CABIN_SOUND_PATH = '/sounds/elevator_inside.ogg';
const SUBSCRIBE_PRELOAD_SQUARES = 5;

/** The grid's acoustic source ids for a car's enclosure and its own sound. */
export const elevatorAudioId = (elevatorId: string, role: 'cabin' | EmitterRole): string => `elevator:${elevatorId}:${role}`;

/** The car's square: where it is on its route while moving, else its landing. */
export function elevatorCarPosition(elevator: Elevator): Listener {
  const landing = elevator.stops.find(stop => stop.id === elevator.landingStopId) ?? elevator.stops[0];
  const live = elevator.live;
  return { x: live?.travelX ?? landing.x, y: live?.travelY ?? landing.y, z: live?.travelZ ?? landing.z };
}

/** Chooses a valid nonzero starting point within the cabin ambience file. */
export function resolveElevatorAmbienceStart(durationSeconds: number, randomValue = Math.random()): number {
  if (!Number.isFinite(durationSeconds) || durationSeconds <= 0) return 0;
  const minimumOffset = Math.min(0.01, durationSeconds / 2);
  const ratio = Math.max(0, Math.min(0.999999, randomValue));
  return minimumOffset + (durationSeconds - minimumOffset) * ratio;
}

/** Whether a car's cabin ambience belongs to this listener: inside it, or within its range. */
export function shouldPlayElevatorAmbience(elevator: Elevator, listener: Listener, occupiedElevatorId: string | null): boolean {
  if (occupiedElevatorId === elevator.id) return true;
  const car = elevatorCarPosition(elevator);
  return Math.hypot(car.x - listener.x, car.y - listener.y, car.z - listener.z)
    <= playbackRange(elevator.emitRange) + SUBSCRIBE_PRELOAD_SQUARES;
}

/**
 * Present a car's emitted sound to the shared item emitter, placed at the car.
 * The emitter plays item-shaped sources; an elevator supplies the same settings.
 */
export function elevatorEmitter(elevator: Elevator, soundUrl: string, role: EmitterRole = 'emit'): WorldItem {
  const car = elevatorCarPosition(elevator);
  return {
    id: elevator.id, type: 'elevator', title: elevator.name, x: car.x, y: car.y, z: car.z, occupiedOffsets: [{ x: 0, y: 0 }],
    createdBy: '', updatedBy: '', createdAt: 0, updatedAt: 0, version: 0, capabilities: [], carrierId: null,
    emitSound: soundUrl,
    soundPlayback: role === 'outsideEmit' ? elevator.outsideSoundPlayback : elevator.soundPlayback,
    soundPlaybackReceivedAt: elevator.soundPlaybackReceivedAt,
    params: role === 'outsideEmit' ? {
      emitSound: soundUrl, emitVolume: elevator.outsideEmitVolume ?? 100, emitRange: elevator.outsideEmitRange ?? 15,
      emitSoundSpeed: elevator.outsideEmitSoundSpeed ?? 50, emitSoundTempo: elevator.outsideEmitSoundTempo ?? 50,
      emitInitialDelay: elevator.outsideEmitInitialDelay ?? 0, emitLoopDelay: elevator.outsideEmitLoopDelay ?? 0,
      emitEffects: elevator.outsideEmitEffects ?? [], directional: elevator.outsideDirectional ?? false, facing: elevator.outsideFacing ?? 0,
    } : {
      emitSound: soundUrl, emitVolume: elevator.emitVolume, emitRange: elevator.emitRange,
      emitSoundSpeed: elevator.emitSoundSpeed, emitSoundTempo: elevator.emitSoundTempo,
      emitInitialDelay: elevator.emitInitialDelay, emitLoopDelay: elevator.emitLoopDelay,
      emitEffects: elevator.emitEffects, directional: elevator.directional, facing: elevator.facing,
    },
  };
}

type Dependencies = {
  audio: Pick<AudioEngine, 'context' | 'ensureContext' | 'getOutputDestinationNode' | 'requestSpatialUpdate'>;
  resolveSoundUrl: (soundPath: string) => string;
  /** The playable URL for a library reference such as `sound:<id>`. */
  librarySoundUrl: (reference: string) => string;
  acousticMix: (anchorId: string) => AcousticMix;
  elevators: () => ReadonlyMap<string, Elevator>;
  occupiedElevatorId: () => string | null;
};

/** Play cabin ambience and both configured elevator loops on the World layer. */
export class ElevatorAudio {
  private readonly cabins = new Map<string, CabinOutput>();
  private readonly emitters: Record<EmitterRole, ItemEmitRuntime>;
  private layerEnabled = true;
  private generation = 0;

  constructor(private readonly deps: Dependencies) {
    const emitter = (role: EmitterRole) => new ItemEmitRuntime(
      deps.audio, deps.resolveSoundUrl,
      item => ({ range: Number(item.params.emitRange), directional: item.params.directional === true, facingDeg: Number(item.params.facing) }),
      item => deps.acousticMix(elevatorAudioId(item.id, role)),
      () => true, () => {}, item => elevatorAudioId(item.id, role), 'world',
    );
    this.emitters = { emit: emitter('emit'), outsideEmit: emitter('outsideEmit') };
  }

  setLayerEnabled(enabled: boolean): void {
    if (enabled === this.layerEnabled) return;
    this.layerEnabled = enabled;
    if (!enabled) this.cleanupAll();
  }

  cleanupAll(): void {
    this.generation++;
    for (const id of Array.from(this.cabins.keys())) this.cleanupCabin(id);
    for (const emitter of Object.values(this.emitters)) emitter.cleanupAll();
  }

  /** Open sources for cars in range and close the rest. */
  async sync(listener: Listener): Promise<void> {
    if (!this.layerEnabled) return;
    const generation = this.generation;
    const occupied = this.deps.occupiedElevatorId();
    const elevators = [...this.deps.elevators().values()];
    const near = elevators.filter(elevator => shouldPlayElevatorAmbience(elevator, listener, occupied));
    for (const id of Array.from(this.cabins.keys())) {
      if (!near.some(elevator => elevator.id === id)) this.cleanupCabin(id);
    }
    let context = this.deps.audio.context;
    for (const elevator of near) {
      if (this.cabins.has(elevator.id)) continue;
      if (!context) {
        await this.deps.audio.ensureContext();
        if (!this.layerEnabled || generation !== this.generation) return;
        context = this.deps.audio.context;
      }
      if (context) this.createCabin(context, elevator.id);
    }
    for (const role of ['emit', 'outsideEmit'] as const) {
      const runtime = this.emitters[role];
      const emitters = elevators.map(elevator => this.emitterItem(elevator, role)).filter(item => item !== null);
      const current = new Set(emitters.map(item => item.id));
      for (const id of Array.from(runtime.activeItemIds())) if (!current.has(id)) runtime.cleanup(id);
      await runtime.sync(emitters, listener);
      if (!this.layerEnabled || generation !== this.generation) return;
    }
  }

  updateSpatialAudio(listener: Listener): void {
    if (!this.layerEnabled) return;
    const context = this.deps.audio.context;
    if (!context) return;
    const elevators = this.deps.elevators();
    const occupied = this.deps.occupiedElevatorId();
    for (const [id, output] of this.cabins) {
      const elevator = elevators.get(id);
      if (!elevator) { this.cleanupCabin(id); continue; }
      const inside = occupied === id;
      const car = elevatorCarPosition(elevator);
      const mix = resolveSpatialMix({
        dx: inside ? 0 : car.x - listener.x, dy: inside ? 0 : car.y - listener.y, dz: inside ? 0 : car.z - listener.z,
        range: inside ? 1 : playbackRange(elevator.emitRange), nearFieldDistance: 1, nearFieldCenterPan: true,
      });
      const acoustic = inside ? { gain: 1, lowpassHz: 20_000 } : normalizeAcousticMix(this.deps.acousticMix(elevatorAudioId(id, 'cabin')));
      renderSource(output, context, mix, acoustic);
    }
    for (const role of ['emit', 'outsideEmit'] as const) {
      const runtime = this.emitters[role];
      const emitters = new Map<string, WorldItem>();
      for (const id of runtime.activeItemIds()) {
        const elevator = elevators.get(id);
        if (!elevator) continue;
        const item = this.emitterItem(elevator, role);
        if (item) emitters.set(id, item);
      }
      runtime.updateSpatialAudio(emitters, listener);
    }
  }

  private emitterItem(elevator: Elevator, role: EmitterRole): WorldItem | null {
    const reference = role === 'outsideEmit' ? elevator.outsideEmitSound : elevator.emitSound;
    const playback = role === 'outsideEmit' ? elevator.outsideSoundPlayback : elevator.soundPlayback;
    const url = playback ? playback.url : reference ? this.deps.librarySoundUrl(reference) : '';
    return url ? elevatorEmitter(elevator, url, role) : null;
  }

  private cleanupCabin(id: string): void {
    const output = this.cabins.get(id);
    if (!output) return;
    output.element.removeEventListener('loadedmetadata', output.onLoadedMetadata);
    output.element.removeEventListener('canplay', output.onCanPlay);
    output.adapter.dispose();
    disconnectSourceRenderer(output);
    this.cabins.delete(id);
  }

  private createCabin(context: AudioContext, id: string): void {
    const sourceId = elevatorAudioId(id, 'cabin');
    try {
      withAudioResources(sourceId, scope => {
        const adapter = createMediaAdapter(context, this.deps.resolveSoundUrl(CABIN_SOUND_PATH), { loop: true, preload: 'metadata' });
        scope.defer(adapter.dispose);
        const { element, source } = adapter;
        const destination = this.deps.audio.getOutputDestinationNode() ?? context.destination;
        const renderer = createSourceRenderer(context, destination, 'item', {
          id: sourceId, ownerId: id, assetId: CABIN_SOUND_PATH, timelineId: sourceId, acousticAnchorId: sourceId, layer: 'world',
        });
        scope.defer(() => disconnectSourceRenderer(renderer));
        source.connect(sourceRendererInput(renderer.gain));
        const startAtRandomOffset = () => {
          const startSeconds = resolveElevatorAmbienceStart(element.duration);
          if (startSeconds <= 0) return false;
          try { element.currentTime = startSeconds; } catch { return false; }
          output.ready = true;
          void adapter.play().catch(() => {
            audioDiagnostics.report({ sourceId, resource: CABIN_SOUND_PATH, kind: 'playback' });
          });
          return true;
        };
        const onCanPlay = () => { startAtRandomOffset(); };
        const onLoadedMetadata = () => {
          if (!startAtRandomOffset()) element.addEventListener('canplay', onCanPlay, { once: true });
        };
        const output: CabinOutput = { ...renderer, adapter, element, onLoadedMetadata, onCanPlay, ready: false };
        element.addEventListener('loadedmetadata', onLoadedMetadata, { once: true });
        scope.defer(() => element.removeEventListener('loadedmetadata', onLoadedMetadata));
        scope.defer(() => element.removeEventListener('canplay', onCanPlay));
        this.cabins.set(id, output);
        this.deps.audio.requestSpatialUpdate?.();
        scope.defer(() => this.cabins.delete(id));
        ownSourceRenderer(output, () => this.cleanupCabin(id));
        element.load();
        scope.commit();
      });
    } catch (error) {
      audioDiagnostics.report({ sourceId, resource: CABIN_SOUND_PATH, kind: 'playback', detail: String(error) });
    }
  }
}
