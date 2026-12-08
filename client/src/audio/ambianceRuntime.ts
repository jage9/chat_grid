import { createMediaAdapter, type MediaAdapter } from './mediaAdapter';
import { withAudioResources } from './audioResources';
import { updateSourceEffects, disconnectSourceEffects } from './sourceEffects';
import { audioDiagnostics } from './diagnostics';
import { ownSourceRenderer, renderSource, sourceRendererInput, createSourceRenderer, disconnectSourceRenderer, } from './sourceRenderer';
import { ambianceAudioId } from './worldAudioIdentity';
import { hearingRadius, type AmbianceRegion, type AmbianceType } from '../state/gameState';
import { normalizeAcousticMix, type AcousticMix } from './acoustics';
import { connectEffectStages, disconnectEffectRuntime, resolveEffectChain, setEffectDistance, type EffectRuntime } from './effects';
import { freshRadioPlaybackUrl } from './mediaUrl';
import { AudioEngine, type SpatialAudioPosition } from './audioEngine';
import type { AudioPreparation } from './teleportTransition';
import {
  resolveSpatialMix,
  SPATIAL_TIME_CONSTANT_SECONDS,
} from './spatial';

const DEFAULT_VOLUME_PERCENT = 25;
const DEFAULT_FADE_DISTANCE = 5;
const PLAY_RETRY_DELAY_MS = 5_000;
const PLAY_MAX_FAILURES = 3;

type AmbianceBounds = {
  minX: number;
  minY: number;
  maxX: number;
  maxY: number;
};

/** Geometry and custom attenuation for one ambience/listener pair. */
export type AmbianceSpatialResolution = {
  source: SpatialAudioPosition;
  distance: number;
  falloff: number;
  volume: number;
  inside: boolean;
};

function clampNumber(value: unknown, minimum: number, maximum: number, fallback: number): number {
  const numeric = typeof value === 'number' && Number.isFinite(value) ? value : fallback;
  return Math.max(minimum, Math.min(maximum, numeric));
}

function getBounds(region: AmbianceRegion): AmbianceBounds | null {
  const coordinates = [region.startX, region.startY, region.endX, region.endY];
  if (!coordinates.every((coordinate) => Number.isFinite(coordinate))) return null;
  return {
    minX: Math.min(region.startX, region.endX),
    minY: Math.min(region.startY, region.endY),
    maxX: Math.max(region.startX, region.endX),
    maxY: Math.max(region.startY, region.endY),
  };
}

function clampTo(value: number, minimum: number, maximum: number): number {
  return Math.max(minimum, Math.min(maximum, value));
}

/** Returns the closest point in an inclusive ambience rectangle. */
export function getAmbianceNearestPoint(
  region: AmbianceRegion,
  listener: Pick<SpatialAudioPosition, 'x' | 'y'>,
): { x: number; y: number } | null {
  const bounds = getBounds(region);
  if (!bounds || !Number.isFinite(listener.x) || !Number.isFinite(listener.y)) return null;
  return {
    x: clampTo(listener.x, bounds.minX, bounds.maxX),
    y: clampTo(listener.y, bounds.minY, bounds.maxY),
  };
}

/**
 * Resolves source position and rectangle attenuation. Every point on the
 * inclusive rectangle has full configured volume and a centered source.
 */
export function resolveAmbianceSpatialResolution(
  region: AmbianceRegion,
  listener: SpatialAudioPosition,
): AmbianceSpatialResolution | null {
  const nearest = getAmbianceNearestPoint(region, listener);
  if (!nearest || !Number.isFinite(region.floorZ)) return null;
  const bounds = getBounds(region);
  if (!bounds) return null;

  const inside = listener.x >= bounds.minX
    && listener.x <= bounds.maxX
    && listener.y >= bounds.minY
    && listener.y <= bounds.maxY
    && listener.z === region.floorZ;
  const distance = Math.hypot(nearest.x - listener.x, nearest.y - listener.y, region.floorZ - listener.z);
  const fadeDistance = clampNumber(region.fadeDistance, 0, 100, DEFAULT_FADE_DISTANCE);
  const falloff = inside
    ? 1
    : fadeDistance > 0
    ? Math.max(0, Math.min(1, 1 - distance / fadeDistance)) ** 2
    : 0;
  const volume = clampNumber(region.volume, 0, 100, DEFAULT_VOLUME_PERCENT) / 100;

  return {
    source: {
      x: nearest.x,
      y: nearest.y,
      z: region.floorZ,
      acousticZoneId: `floor:${region.floorZ}`,
      acousticAnchorId: ambianceAudioId(region.id),
    },
    distance,
    falloff,
    volume,
    inside,
  };
}

/** Cabin listeners approach regions vertically; outdoor listeners stay on their floor. */
export function isAmbianceOnListenerFloor(region: AmbianceRegion, listener: SpatialAudioPosition): boolean {
  return Number.isFinite(region.floorZ) && (region.floorZ === listener.z || listener.acousticZoneId.startsWith('elevator:'));
}

function isAmbianceAudibleAt(region: AmbianceRegion, listener: SpatialAudioPosition): boolean {
  const resolution = resolveAmbianceSpatialResolution(region, listener);
  return Boolean(resolution && isAmbianceOnListenerFloor(region, listener) && (resolution.inside || resolution.falloff > 0));
}

type SharedMediaSource = {
  adapter: MediaAdapter;
  url: string;
  element: HTMLAudioElement;
  source: MediaElementAudioSourceNode;
  references: number;
  playPending: boolean;
  started: boolean;
};

/** `volume` is the library sound's own percent, applied on top of the region's. */
type PlayableAmbiance = AmbianceType & { kind?: "recording" | "stream"; volume?: number };

type AmbianceOutput = {
  soundId: string;
  url: string;
  effectInput: GainNode;
  effectKey: string;
  effectRuntime: EffectRuntime | null;
  gain: GainNode;
  occlusionFilter: BiquadFilterNode;
  panner: PannerNode;
  media: SharedMediaSource;
  silentUntil?: number;
};

type PlayFailure = {
  failures: number;
  nextRetryAtMs: number;
};

/**
 * Runs looping rectangle ambience through the shared spatial renderer.
 * Browser media elements are used for catalog sounds: the shipped set is six
 * long Ogg files, so streaming avoids retaining their roughly 120 MB decoded
 * footprint. A shared element per URL still permits overlapping regions to
 * have independent gain, filtering, and panning.
 */
export class AmbianceRuntime {
  private readonly outputs = new Map<string, AmbianceOutput>();
  private readonly types = new Map<string, AmbianceType>();
  private readonly mediaSources = new Map<string, SharedMediaSource>();
  private readonly playFailures = new Map<string, PlayFailure>();
  private layerEnabled = true;
  private generation = 0;
  private contextSetup: Promise<void> | null = null;

  constructor(
    private readonly audio: AudioEngine,
    private readonly getAcousticMix: (source: SpatialAudioPosition, listener: SpatialAudioPosition) => AcousticMix,
    private readonly resolveType: (reference: string) => PlayableAmbiance | undefined = () => undefined,
  ) {}

  soundType(reference: string): PlayableAmbiance | undefined {
    return this.resolveType(reference) ?? this.types.get(reference);
  }

  /** Replaces the server-provided ambience sound catalog. */
  setTypes(types: Iterable<AmbianceType>): void {
    this.types.clear();
    for (const type of types) {
      if (!type || typeof type.id !== 'string' || typeof type.url !== 'string' || !type.url.trim()) continue;
      this.types.set(type.id, type);
    }
  }

  /** Synchronizes active regions and applies the current listener mix. */
  update(
    ambiances: Iterable<AmbianceRegion>,
    listener: SpatialAudioPosition,
    enabled: boolean,
    preparation: AudioPreparation | null = null,
  ): void {
    if (!enabled) {
      if (this.layerEnabled) this.generation += 1;
      this.layerEnabled = false;
      this.cleanupOutputs();
      return;
    }
    this.layerEnabled = true;

    // The normal app creates its AudioContext from a user gesture before the
    // game loop starts. If a reconnect races that setup, wait for the next
    // frame rather than constructing a graph against a missing context.
    if (!this.audio.context) {
      this.ensureContext();
      return;
    }

    const activeIds = new Set<string>();
    for (const region of ambiances) {
      if (!region || typeof region.id !== 'string') continue;
      const type = this.soundType(region.soundId);
      const planned = !preparation || preparation.planned(ambianceAudioId(region.id));
      if (type && preparation && planned && !isAmbianceAudibleAt(region, listener)
        && preparation.points.some(point => isAmbianceAudibleAt(region, point))) {
        // Start a planned destination or route region silently; spatial mixing takes over on approach.
        const output = this.ensureOutput(region, type);
        if (!output) continue;
        activeIds.add(region.id);
        output.silentUntil = undefined;
        renderSource(output, this.audio.context, null, { gain: 1, lowpassHz: 20_000 }, SPATIAL_TIME_CONSTANT_SECONDS);
        void this.tryStartMedia(output.media, this.generation);
        continue;
      }
      const resolution = resolveAmbianceSpatialResolution(region, listener);
      if (!type || !resolution || !isAmbianceOnListenerFloor(region, listener)) {
        this.cleanupOutput(region.id);
        continue;
      }

      if (!resolution.inside && resolution.falloff <= 0) {
        const output = this.outputs.get(region.id);
        if (output) {
          const now = this.audio.context.currentTime;
          if (output.silentUntil === undefined) {
            renderSource(output, this.audio.context, null, { gain: 1, lowpassHz: 20_000 }, SPATIAL_TIME_CONSTANT_SECONDS);
            output.silentUntil = now + SPATIAL_TIME_CONSTANT_SECONDS * 6;
          }
          if (now < output.silentUntil) activeIds.add(region.id);
          else this.cleanupOutput(region.id);
        }
        continue;
      }

      activeIds.add(region.id);
      // During a teleport, open only regions the grid planned for the trip.
      if (!planned && !this.outputs.has(region.id)) continue;
      const output = this.ensureOutput(region, type);
      if (!output) continue;
      output.silentUntil = undefined;
      this.applyOutputMix(output, region, listener);
      void this.tryStartMedia(output.media, this.generation);
    }

    for (const regionId of Array.from(this.outputs.keys())) {
      if (!activeIds.has(regionId)) this.cleanupOutput(regionId);
    }
  }

  private ensureOutput(region: AmbianceRegion, type: PlayableAmbiance): AmbianceOutput | undefined {
    let output = this.outputs.get(region.id);
    if (output && (output.soundId !== region.soundId || output.url !== type.url)) {
      this.cleanupOutput(region.id);
      output = undefined;
    }
    if (output) return output;
    if (!this.canAttemptPlay(type.url)) return undefined;
    const created = this.createOutput(region, type);
    if (!created) return undefined;
    this.outputs.set(region.id, created);
    ownSourceRenderer(created, () => this.cleanupOutput(region.id));
    return created;
  }

  /** Stops current playback, invalidates late play promises, and is reusable. */
  cleanup(): void {
    this.generation += 1;
    this.layerEnabled = false;
    this.cleanupOutputs();
    this.playFailures.clear();
  }

  private ensureContext(): void {
    if (this.contextSetup) return;
    this.contextSetup = this.audio.ensureContext()
      .catch(() => undefined)
      .finally(() => {
        this.contextSetup = null;
      });
  }

  private cleanupOutputs(): void {
    for (const regionId of Array.from(this.outputs.keys())) this.cleanupOutput(regionId);
    for (const url of Array.from(this.mediaSources.keys())) this.releaseMediaSource(url);
  }

  private cleanupOutput(regionId: string): void {
    const output = this.outputs.get(regionId);
    if (!output) return;
    this.outputs.delete(regionId);
    try {
      output.media.source.disconnect(output.effectInput);
    } catch {
      // Ignore stale graph disconnects.
    }
    output.media.references -= 1;
    if (output.media.references <= 0) this.releaseMediaSource(output.media.url);
    disconnectSourceEffects(output);
    disconnectSourceRenderer(output);
  }

  private releaseMediaSource(url: string): void {
    const media = this.mediaSources.get(url);
    if (!media) return;
    this.mediaSources.delete(url);
    media.playPending = false;
    media.started = false;
    media.adapter.dispose();
  }

  private canAttemptPlay(url: string): boolean {
    const failure = this.playFailures.get(url);
    return !failure || (failure.failures < PLAY_MAX_FAILURES && Date.now() >= failure.nextRetryAtMs);
  }

  private notePlayFailure(url: string): void {
    const previous = this.playFailures.get(url);
    this.playFailures.set(url, {
      failures: (previous?.failures ?? 0) + 1,
      nextRetryAtMs: Date.now() + PLAY_RETRY_DELAY_MS,
    });
  }

  private createOutput(region: AmbianceRegion, type: PlayableAmbiance): AmbianceOutput | null {
    const context = this.audio.context;
    if (!context || typeof Audio !== 'function') {
      this.notePlayFailure(type.url);
      return null;
    }
    const sourceId = `ambiance:${region.id}`;
    try {
      return withAudioResources(sourceId, scope => {
        const renderer = createSourceRenderer(context, this.audio.getOutputDestinationNode() ?? context.destination, 'ambiance', {
          id: sourceId, ownerId: region.id, assetId: type.url, timelineId: type.url, acousticAnchorId: ambianceAudioId(region.id), layer: 'world',
        });
        scope.defer(() => disconnectSourceRenderer(renderer));
        let media = this.mediaSources.get(type.url);
        if (!media) {
          const adapter = createMediaAdapter(context, type.kind === 'stream' ? freshRadioPlaybackUrl(type.url) : type.url, { loop: type.kind !== 'stream', reset: true });
          const { element, source } = adapter;
          media = { adapter, url: type.url, element, source, references: 0, playPending: false, started: false };
          this.mediaSources.set(type.url, media);
          scope.defer(() => this.releaseMediaSource(type.url));
        }
        const effectInput = scope.node(context.createGain());
        scope.connect(media.source, effectInput);
        const stages = resolveEffectChain(region.effects);
        const effectRuntime = connectEffectStages(context, effectInput, sourceRendererInput(renderer.gain), stages);
        scope.defer(() => disconnectEffectRuntime(effectRuntime));
        const effectKey = JSON.stringify(stages);
        media.references += 1;
        scope.commit();
        return { ...renderer, soundId: region.soundId, url: type.url, media, effectInput, effectRuntime, effectKey };
      });
    } catch (error) {
      audioDiagnostics.report({ sourceId, resource: type.url, kind: 'playback', detail: String(error) });
      this.notePlayFailure(type.url);
      return null;
    }
  }

  private async tryStartMedia(media: SharedMediaSource, generation: number): Promise<void> {
    if (!this.layerEnabled || generation !== this.generation || media.started || media.playPending) return;
    if (!this.canAttemptPlay(media.url)) return;
    media.playPending = true;
    try {
      const result = media.adapter.play();
      if (result && typeof result.then === 'function') await result;
      if (this.layerEnabled && generation === this.generation && this.mediaSources.get(media.url) === media) {
        media.started = true;
        this.clearPlayFailure(media.url);
      }
    } catch {
      if (this.layerEnabled && generation === this.generation && this.mediaSources.get(media.url) === media) {
        audioDiagnostics.report({ sourceId: `ambiance:${media.url}`, resource: media.url, kind: 'playback' });
        this.notePlayFailure(media.url);
      }
    } finally {
      media.playPending = false;
    }
  }

  private clearPlayFailure(url: string): void {
    this.playFailures.delete(url);
  }

  private applyOutputMix(
    output: AmbianceOutput,
    region: AmbianceRegion,
    listener: SpatialAudioPosition,
  ): void {
    const resolution = resolveAmbianceSpatialResolution(region, listener);
    const audioCtx = this.audio.context;
    if (!audioCtx || !resolution || !isAmbianceOnListenerFloor(region, listener)) return;

    const stages = resolveEffectChain(region.effects);
    updateSourceEffects(output, audioCtx, stages);
    setEffectDistance(output.effectRuntime, resolution.distance);
    let acoustic: AcousticMix;
    try {
      const resolvedAcoustic = this.getAcousticMix(resolution.source, listener);
      if (!Number.isFinite(resolvedAcoustic.gain)) throw new Error('Invalid acoustic gain');
      acoustic = normalizeAcousticMix(resolvedAcoustic);
    } catch {
      // Acoustic routing is fail-closed if world state changes during a frame.
      acoustic = { gain: 0, lowpassHz: 20 };
    }


    const fadeDistance = clampNumber(region.fadeDistance, 0, 100, DEFAULT_FADE_DISTANCE);
    const range = Math.max(1, hearingRadius, fadeDistance);
    const baseMix = resolution.falloff > 0
      ? resolveSpatialMix({
          dx: resolution.source.x - listener.x,
          dy: resolution.source.y - listener.y,
          dz: resolution.source.z - listener.z,
          range,
        })
      : null;
    // Keep resolveSpatialMix's shared direction/pan, but replace its shaped
    // distance gain with the rectangle's squared falloff.
    const mix = baseMix
      ? { ...baseMix, gain: resolution.volume * resolution.falloff * (this.soundType(region.soundId)?.volume ?? 100) / 100 }
      : null;
    renderSource(output, audioCtx, mix, acoustic, undefined, resolution.source);
  }
}
