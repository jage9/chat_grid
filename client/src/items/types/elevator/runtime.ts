import { itemAudioId } from '../../../audio/worldAudioIdentity';
import { createMediaAdapter, type MediaAdapter } from '../../../audio/mediaAdapter';
import { hearingRadius, type WorldItem } from '../../../state/gameState';
import { AudioEngine } from '../../../audio/audioEngine';
import { ownSourceRenderer, renderSource, createSourceRenderer, disconnectSourceRenderer, sourceRendererInput, } from '../../../audio/sourceRenderer';
import { audioDiagnostics } from '../../../audio/diagnostics';
import { withAudioResources } from '../../../audio/audioResources';
import {
  resolveSpatialMix,
} from '../../../audio/spatial';
import { normalizeAcousticMix, type AcousticMix } from '../../../audio/acoustics';
import { elevatorCarPosition } from './geometry';

type ElevatorOutput = {
  adapter: MediaAdapter;
  element: HTMLAudioElement;
  gain: GainNode;
  occlusionFilter: BiquadFilterNode;
  panner: PannerNode;
  onLoadedMetadata: () => void;
  onCanPlay: () => void;
  ready: boolean;
};

type ElevatorSpatialConfig = {
  range: number;
};

const CABIN_SOUND_PATH = '/sounds/elevator_inside.ogg';
const SUBSCRIBE_PRELOAD_SQUARES = 5;

/** Chooses a valid nonzero starting point within the cabin ambience file. */
export function resolveElevatorAmbienceStart(
  durationSeconds: number,
  randomValue = Math.random(),
): number {
  if (!Number.isFinite(durationSeconds) || durationSeconds <= 0) return 0;
  const minimumOffset = Math.min(0.01, durationSeconds / 2);
  const ratio = Math.max(0, Math.min(0.999999, randomValue));
  return minimumOffset + (durationSeconds - minimumOffset) * ratio;
}

/** Returns whether one elevator ambience source is relevant to this listener. */
export function shouldPlayElevatorAmbience(
  item: WorldItem,
  listenerPosition: { x: number; y: number; z: number },
  occupiedElevatorId: string | null,
  range: number,
): boolean {
  if (item.type !== 'elevator') return false;
  if (occupiedElevatorId === item.id) return true;
  const car = elevatorCarPosition(item);
  return Math.hypot(car.x - listenerPosition.x, car.y - listenerPosition.y, car.z - listenerPosition.z)
    <= Math.max(1, range || hearingRadius) + SUBSCRIBE_PRELOAD_SQUARES;
}

/** Plays the built-in elevator cabin ambience for riders and nearby moving or parked cars. */
export class ElevatorAudioRuntime {
  private readonly outputs = new Map<string, ElevatorOutput>();
  private layerEnabled = true;
  private generation = 0;

  constructor(
    private readonly audio: AudioEngine,
    private readonly resolveSoundUrl: (soundPath: string) => string,
    private readonly getSpatialConfig: (item: WorldItem) => ElevatorSpatialConfig,
    private readonly getOccupiedElevatorId: () => string | null,
    private readonly getDoorAcousticMix: (item: WorldItem) => AcousticMix,
  ) {}

  cleanup(itemId: string): void {
    const output = this.outputs.get(itemId);
    if (!output) return;
    output.element.removeEventListener('loadedmetadata', output.onLoadedMetadata);
    output.element.removeEventListener('canplay', output.onCanPlay);
    output.adapter.dispose();
    disconnectSourceRenderer(output);
    this.outputs.delete(itemId);
  }

  cleanupAll(): void {
    this.generation++;
    for (const itemId of Array.from(this.outputs.keys())) {
      this.cleanup(itemId);
    }
  }

  async setLayerEnabled(
    enabled: boolean,
    items: Iterable<WorldItem>,
    listenerPosition: { x: number; y: number; z: number },
  ): Promise<void> {
    this.layerEnabled = enabled;
    if (!enabled) {
      this.cleanupAll();
      return;
    }
    await this.sync(items, listenerPosition);
  }

  async sync(
    items: Iterable<WorldItem>,
    listenerPosition: { x: number; y: number; z: number },
  ): Promise<void> {
    if (!this.layerEnabled) {
      this.cleanupAll();
      return;
    }
    const validIds = new Set<string>();
    const generation = this.generation;
    let audioCtx = this.audio.context;

    for (const item of items) {
      if (!this.shouldPlay(item, listenerPosition)) {
        this.cleanup(item.id);
        continue;
      }
      validIds.add(item.id);
      if (this.outputs.has(item.id)) continue;
      if (!audioCtx) {
        await this.audio.ensureContext();
        if (!this.layerEnabled || generation !== this.generation) return;
        audioCtx = this.audio.context;
      }
      if (!audioCtx) continue;

      this.createOutput(audioCtx, item);
    }

    for (const itemId of Array.from(this.outputs.keys())) {
      if (!validIds.has(itemId)) this.cleanup(itemId);
    }
  }

  private createOutput(audioCtx: AudioContext, item: WorldItem): void {
    const sourceId = `elevator:${item.id}`;
    try {
      withAudioResources(sourceId, scope => {
        const adapter = createMediaAdapter(audioCtx, this.resolveSoundUrl(CABIN_SOUND_PATH), { loop: true, preload: 'metadata' });
        scope.defer(adapter.dispose);
        const { element, source } = adapter;
        const destination = this.audio.getOutputDestinationNode() ?? audioCtx.destination;
        const renderer = createSourceRenderer(audioCtx, destination, 'item', {
          id: sourceId, ownerId: item.id, assetId: CABIN_SOUND_PATH, timelineId: sourceId,
          acousticAnchorId: itemAudioId(item.id, 'cabin'), layer: 'item',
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
        const output = { ...renderer, adapter, element, onLoadedMetadata, onCanPlay, ready: false };
        element.addEventListener('loadedmetadata', onLoadedMetadata, { once: true });
        scope.defer(() => element.removeEventListener('loadedmetadata', onLoadedMetadata));
        scope.defer(() => element.removeEventListener('canplay', onCanPlay));
        this.outputs.set(item.id, output);
        scope.defer(() => this.outputs.delete(item.id));
        ownSourceRenderer(output, () => this.cleanup(item.id));
        element.load();
        scope.commit();
      });
    } catch (error) {
      audioDiagnostics.report({ sourceId, resource: CABIN_SOUND_PATH, kind: 'playback', detail: String(error) });
    }
  }

  updateSpatialAudio(
    items: ReadonlyMap<string, WorldItem>,
    playerPosition: { x: number; y: number; z: number },
  ): void {
    if (!this.layerEnabled) return;
    const audioCtx = this.audio.context;
    if (!audioCtx) return;
    const occupiedElevatorId = this.getOccupiedElevatorId();

    for (const [itemId, output] of this.outputs.entries()) {
      const item = items.get(itemId);
      if (!item) {
        this.cleanup(itemId);
        continue;
      }
      const inside = occupiedElevatorId === item.id;
      const car = elevatorCarPosition(item);
      const spatialConfig = this.getSpatialConfig(item);
      const mix = inside
        ? resolveSpatialMix({
            dx: 0,
            dy: 0,
            dz: 0,
            range: 1,
            nearFieldDistance: 1,
            nearFieldCenterPan: true,
          })
        : resolveSpatialMix({
            dx: car.x - playerPosition.x,
            dy: car.y - playerPosition.y,
            dz: car.z - playerPosition.z,
            range: Math.max(1, spatialConfig.range || hearingRadius),
            nearFieldDistance: 1,
            nearFieldCenterPan: true,
          });
      const acoustic = inside ? { gain: 1, lowpassHz: 20_000 } : normalizeAcousticMix(this.getDoorAcousticMix(item));
      renderSource(output, audioCtx, mix, acoustic);
    }
  }

  private shouldPlay(
    item: WorldItem,
    listenerPosition: { x: number; y: number; z: number },
  ): boolean {
    const range = Math.max(1, this.getSpatialConfig(item).range || hearingRadius);
    return shouldPlayElevatorAmbience(
      item,
      listenerPosition,
      this.getOccupiedElevatorId(),
      range,
    );
  }
}
