import { itemAudioId } from './worldAudioIdentity';
import { createMediaAdapter, type MediaAdapter } from './mediaAdapter';
import { updateSourceEffects, disconnectSourceEffects } from './sourceEffects';
import { audioDiagnostics } from './diagnostics';
import { withAudioResources } from './audioResources';
import { ownSourceRenderer, renderSource, sourceRendererInput, createSourceRenderer, disconnectSourceRenderer, } from './sourceRenderer';
import { resolveEmitRates as resolveRates } from './emitRates';
import type { WorldItem } from '../state/gameState';
import { getItemTypeGlobalProperties } from '../items/itemRegistry';
import type { AudioEngine } from './audioEngine';
import { connectEffectStages, disconnectEffectRuntime, resolveEffectChain, setEffectDistance, type EffectRuntime } from './effects';
import { emitterTimelinePosition, playbackSourceKey, resolveItemEmitSound, seekToPlaylistPlayhead } from './itemSoundSource';
import { acquireStreamMedia } from './streamMedia';

export { resolveItemEmitSound } from './itemSoundSource';
import {
  resolveSpatialMix,
} from './spatial';
import { volumePercentToGain } from './volume';
import { normalizeAcousticMix, type AcousticMix } from './acoustics';
import { audioAdmissionBounds, itemInListenerRange, playbackRange, resolveWorldItemSourcePosition } from './worldItemPosition';

type EmitOutput = {
  adapter: MediaAdapter;
  soundUrl: string;
  sourceKey: string;
  element: HTMLAudioElement;
  onEnded: () => void;
  onPlaying?: () => void;
  onMetadata?: () => void;
  releasePlayhead: () => void;
  effectInput: GainNode;
  effectRuntime: EffectRuntime | null;
  effectKey: string;
  initialDelaySeconds: number;
  loopDelaySeconds: number;
  gain: GainNode;
  occlusionFilter: BiquadFilterNode;
  panner: PannerNode;
  timelineSync?: (rate: number, initialDelay: number, loopDelay: number) => boolean;
  timelineReady: boolean;
  timelineRate: number;
  timelineInitialDelay: number;
  timelineLoopDelay: number;
};

type EmitResumeState = {
  soundUrl: string;
  savedAtMs: number;
  currentTimeSeconds: number;
  playbackRate: number;
  loopDelaySeconds: number;
  durationSeconds: number | null;
  wasPlaying: boolean;
};

type EmitSpatialConfig = {
  range: number;
  directional: boolean;
  facingDeg: number;
};

/** Returns whether an item belongs in the generic emitted-audio runtime. */
export function isItemEmitPlaybackEligible(item: WorldItem): boolean {
  return item.params.enabled !== false && resolveItemEmitSound(item) !== '';
}

const ITEM_EMIT_BASE_GAIN = 1;
const SUBSCRIBE_PRELOAD_SQUARES = 5;
const UNSUBSCRIBE_HYSTERESIS_SQUARES = 8;
const STREAM_PLAY_RETRY_MS = 5000;
const STREAM_PLAY_MAX_RETRIES = 6;
const STREAM_PLAY_RESET_COOLDOWN_MS = 60000;

/** Resolves effective emit playback/pitch settings from item params with global fallbacks. */
function resolveEmitRates(item: WorldItem): { playbackRate: number; preservePitch: boolean } {
  return resolveRates(item.params, getItemTypeGlobalProperties(item.type));
}

/** Resolves the optional emit loop delay in seconds from item params. */
function resolveEmitLoopDelaySeconds(item: WorldItem): number {
  const globals = getItemTypeGlobalProperties(item.type);
  const delaySeconds = Number(item.params.emitLoopDelay ?? globals.emitLoopDelay ?? 0);
  const clamped = Number.isFinite(delaySeconds) ? Math.max(0, Math.min(300, delaySeconds)) : 0;
  return Math.round(clamped * 10) / 10;
}

/** Resolves the optional emit initial delay in seconds from item params. */
function resolveEmitInitialDelaySeconds(item: WorldItem): number {
  const globals = getItemTypeGlobalProperties(item.type);
  const delaySeconds = Number(item.params.emitInitialDelay ?? globals.emitInitialDelay ?? 0);
  const clamped = Number.isFinite(delaySeconds) ? Math.max(0, Math.min(300, delaySeconds)) : 0;
  return Math.round(clamped * 10) / 10;
}

export class ItemEmitRuntime {
  private readonly outputs = new Map<string, EmitOutput>();
  private readonly resumeStateByItemId = new Map<string, EmitResumeState>();
  private readonly pendingEmitStarts = new Set<string>();
  private readonly nextEmitStartAtMs = new Map<string, number>();
  private readonly emitStartFailureCount = new Map<string, number>();
  private layerEnabled = true;
  private generation = 0;

  constructor(
    private readonly audio: Pick<AudioEngine, 'context' | 'ensureContext' | 'getOutputDestinationNode' | 'requestSpatialUpdate'>,
    private readonly resolveSoundUrl: (soundPath: string) => string,
    private readonly getSpatialConfig: (item: WorldItem) => EmitSpatialConfig,
    private readonly getAcousticMix: (item: WorldItem) => AcousticMix = () => ({ gain: 1, lowpassHz: 20_000 }),
    private readonly ownsPlayback: (item: WorldItem) => boolean = () => true,
    private readonly reportFailure: (itemId: string) => void = () => {},
    /** The grid's acoustic source for this sound; elevators publish their own. */
    private readonly anchorOf: (item: WorldItem) => string = item => itemAudioId(item.id),
    /** The audio layer that mutes these sources; world structures use the World layer. */
    private readonly layer: 'item' | 'world' = 'item',
  ) {}

  admissionBounds(item: WorldItem) {
    if (!this.ownsPlayback(item) || !isItemEmitPlaybackEligible(item)) return;
    return audioAdmissionBounds(item, playbackRange(this.getSpatialConfig(item).range) + SUBSCRIBE_PRELOAD_SQUARES);
  }

  activeItemIds(): Iterable<string> { return this.outputs.keys(); }

  cleanup(itemId: string, options?: { preserveSchedule?: boolean }): void {
    const preserveSchedule = options?.preserveSchedule === true;
    const output = this.outputs.get(itemId);
    if (output) {
      if (preserveSchedule) {
        const duration = Number(output.element.duration);
        this.resumeStateByItemId.set(itemId, {
          soundUrl: output.soundUrl,
          savedAtMs: Date.now(),
          currentTimeSeconds: Number.isFinite(output.element.currentTime) ? Math.max(0, output.element.currentTime) : 0,
          playbackRate: Number.isFinite(output.element.playbackRate) && output.element.playbackRate > 0 ? output.element.playbackRate : 1,
          loopDelaySeconds: output.loopDelaySeconds,
          durationSeconds: Number.isFinite(duration) && duration > 0 ? duration : null,
          wasPlaying: !output.element.paused,
        });
      }
      output.element.removeEventListener('ended', output.onEnded);
      if (output.onPlaying) output.element.removeEventListener('playing', output.onPlaying);
      if (output.onMetadata) output.element.removeEventListener('loadedmetadata', output.onMetadata);
      output.releasePlayhead();
      try { output.adapter.source.disconnect(output.effectInput); } catch { /* Already detached. */ }
      output.adapter.dispose();
      disconnectSourceEffects(output);
      disconnectSourceRenderer(output);
      this.outputs.delete(itemId);
    }
    this.pendingEmitStarts.delete(itemId);
    if (!preserveSchedule) {
      this.resumeStateByItemId.delete(itemId);
      this.nextEmitStartAtMs.delete(itemId);
    }
    this.emitStartFailureCount.delete(itemId);
  }

  /** Offer a local retry after the last playback start failed. */
  canRetry(itemId: string): boolean {
    return this.outputs.has(itemId) && (this.emitStartFailureCount.get(itemId) ?? 0) > 0;
  }

  /** Restart only the current listener's audio attempt. */
  retry(itemId: string): void {
    const output = this.outputs.get(itemId);
    if (!output) return;
    this.nextEmitStartAtMs.delete(itemId);
    this.emitStartFailureCount.delete(itemId);
    this.tryStartEmitPlayback(itemId, output.element);
  }

  cleanupAll(): void {
    this.generation += 1;
    for (const itemId of Array.from(this.outputs.keys())) {
      this.cleanup(itemId);
    }
    this.resumeStateByItemId.clear();
    this.nextEmitStartAtMs.clear();
  }

  setLayerEnabled(enabled: boolean): void {
    if (enabled === this.layerEnabled) return;
    this.layerEnabled = enabled;
    if (!enabled) this.cleanupAll();
  }

  async sync(
    items: Iterable<WorldItem>,
    listener: { x: number; y: number; z: number },
    isCurrentItem: (item: WorldItem) => boolean = () => true,
    prepared: (item: WorldItem) => boolean = () => false,
  ): Promise<void> {
    if (!this.layerEnabled) return;
    const generation = this.generation;
    const validIds = new Set<string>();
    let audioCtx = this.audio.context;

    for (const item of items) {
      if (!this.ownsPlayback(item) || !isItemEmitPlaybackEligible(item)) {
        this.cleanup(item.id);
        continue;
      }
      const soundUrl = this.resolveSoundUrl(resolveItemEmitSound(item));
      if (!soundUrl) {
        this.cleanup(item.id);
        continue;
      }
      if (!prepared(item) && !this.shouldKeepRuntime(item, listener, this.outputs.has(item.id))) {
        this.cleanup(item.id, { preserveSchedule: true });
        continue;
      }
      validIds.add(item.id);
      const existing = this.outputs.get(item.id);
      const sourceKey = playbackSourceKey(item, soundUrl);
      if (existing && existing.sourceKey === sourceKey) {
        this.resumeStateByItemId.delete(item.id);
        continue;
      }
      if (existing) {
        this.cleanup(item.id);
      }
      if (!audioCtx) {
        await this.audio.ensureContext();
        if (!this.layerEnabled || generation !== this.generation) return;
        audioCtx = this.audio.context;
      }
      if (!audioCtx || !isCurrentItem(item)) {
        continue;
      }
      const playback = this.createOutput(audioCtx, item, soundUrl, sourceKey);
      if (!playback) continue;
      const { output, managed, streaming } = playback;
      const { element, initialDelaySeconds } = output;
      const resumeState = this.resumeStateByItemId.get(item.id);
      const matchingResumeState = !managed && !streaming && !output.timelineSync && resumeState && resumeState.soundUrl === soundUrl ? resumeState : null;
      if (matchingResumeState) {
        const nowMs = Date.now();
        const elapsedSeconds = Math.max(0, (nowMs - matchingResumeState.savedAtMs) / 1000);
        const effectiveRate = matchingResumeState.playbackRate > 0 ? matchingResumeState.playbackRate : 1;
        const durationSeconds = matchingResumeState.durationSeconds;
        if (durationSeconds && durationSeconds > 0) {
          const loopDelaySeconds = Math.max(0, matchingResumeState.loopDelaySeconds);
          const playWallSeconds = durationSeconds / effectiveRate;
          const cycleWallSeconds = playWallSeconds + loopDelaySeconds;
          const seekAndPlayNow = (targetTimeSeconds: number) => {
            const clampedTarget = Math.min(Math.max(0, targetTimeSeconds), Math.max(0, durationSeconds - 0.01));
            const applySeek = () => {
              try {
                element.currentTime = clampedTarget;
              } catch {
                // Ignore seek failures before metadata is fully available.
              }
            };
            applySeek();
            element.addEventListener('loadedmetadata', applySeek, { once: true });
            this.nextEmitStartAtMs.delete(item.id);
          };
          const scheduleAfterSeconds = (seconds: number) => {
            this.nextEmitStartAtMs.set(item.id, nowMs + Math.max(0, seconds) * 1000);
          };
          const scheduledStartMs = this.nextEmitStartAtMs.get(item.id);
          if (scheduledStartMs !== undefined) {
            if (nowMs < scheduledStartMs) {
              // Still in delay window tracked while runtime was out of range.
            } else if (cycleWallSeconds > 0) {
              const sinceStartSeconds = Math.max(0, (nowMs - scheduledStartMs) / 1000);
              const inCycleSeconds = sinceStartSeconds % cycleWallSeconds;
              if (inCycleSeconds < playWallSeconds) {
                seekAndPlayNow(inCycleSeconds * effectiveRate);
              } else {
                scheduleAfterSeconds(cycleWallSeconds - inCycleSeconds);
              }
            } else {
              seekAndPlayNow(0);
            }
          } else if (matchingResumeState.wasPlaying) {
            const playRemainingWallSeconds = Math.max(
              0,
              (durationSeconds - Math.max(0, matchingResumeState.currentTimeSeconds)) / effectiveRate,
            );
            if (elapsedSeconds < playRemainingWallSeconds) {
              seekAndPlayNow(Math.max(0, matchingResumeState.currentTimeSeconds) + elapsedSeconds * effectiveRate);
            } else {
              const afterTrackSeconds = elapsedSeconds - playRemainingWallSeconds;
              if (cycleWallSeconds > 0) {
                const inCycleSeconds = afterTrackSeconds % cycleWallSeconds;
                if (inCycleSeconds < loopDelaySeconds) {
                  scheduleAfterSeconds(loopDelaySeconds - inCycleSeconds);
                } else {
                  seekAndPlayNow((inCycleSeconds - loopDelaySeconds) * effectiveRate);
                }
              } else {
                seekAndPlayNow(0);
              }
            }
          } else {
            // Saved while paused/ended with no known schedule: treat as delay-first state.
            if (elapsedSeconds < loopDelaySeconds) {
              scheduleAfterSeconds(loopDelaySeconds - elapsedSeconds);
            } else if (cycleWallSeconds > 0) {
              const afterDelaySeconds = elapsedSeconds - loopDelaySeconds;
              const inCycleSeconds = afterDelaySeconds % cycleWallSeconds;
              if (inCycleSeconds < playWallSeconds) {
                seekAndPlayNow(inCycleSeconds * effectiveRate);
              } else {
                scheduleAfterSeconds(cycleWallSeconds - inCycleSeconds);
              }
            } else {
              seekAndPlayNow(0);
            }
          }
        }
      }
      this.outputs.set(item.id, output);
      if (output.timelineSync) {
        const align = () => {
          output.timelineReady = true;
          output.timelineSync?.(output.timelineRate, output.timelineInitialDelay, output.timelineLoopDelay);
          this.tryStartEmitPlayback(item.id, element);
        };
        if (element.readyState >= 1 && Number.isFinite(element.duration) && element.duration > 0) {
          output.timelineSync(output.timelineRate, output.timelineInitialDelay, output.timelineLoopDelay);
        } else {
          output.timelineReady = false;
          output.onMetadata = align;
          element.addEventListener('loadedmetadata', align, { once: true });
        }
      }
      this.audio.requestSpatialUpdate?.();
      ownSourceRenderer(output, () => this.cleanup(item.id));
      if (!managed && !output.timelineSync && !matchingResumeState && !this.nextEmitStartAtMs.has(item.id) && initialDelaySeconds > 0) {
        this.nextEmitStartAtMs.set(item.id, Date.now() + initialDelaySeconds * 1000);
      }
      this.resumeStateByItemId.delete(item.id);
      this.tryStartEmitPlayback(item.id, element);
    }

    for (const itemId of Array.from(this.outputs.keys())) {
      if (!validIds.has(itemId)) {
        this.cleanup(itemId);
      }
    }

  }

  private createOutput(audioCtx: AudioContext, item: WorldItem, soundUrl: string, sourceKey: string) {
    const sourceId = this.anchorOf(item);
    try {
      return withAudioResources(sourceId, scope => {
        const playback = item.soundPlayback;
        const managed = playback?.kind === 'playlist';
        const streaming = (playback?.entryKind ?? playback?.kind) === 'stream';
        const synchronizedRecording = playback?.kind === 'recording'
          && playback.sequence != null && playback.entryKind === 'recording';
        const adapter = streaming ? acquireStreamMedia(audioCtx, soundUrl) : createMediaAdapter(audioCtx, soundUrl, {
          loop: false,
          preload: synchronizedRecording ? 'metadata' : 'none',
        });
        scope.defer(adapter.dispose);
        const { element, source } = adapter;
        const releasePlayhead = seekToPlaylistPlayhead(element, item);
        scope.defer(releasePlayhead);
        const effectInput = scope.node(audioCtx.createGain());
        const renderer = createSourceRenderer(audioCtx, this.audio.getOutputDestinationNode() ?? audioCtx.destination, 'item', {
          id: sourceId, ownerId: item.id, assetId: soundUrl, timelineId: managed ? sourceKey : `emit:${item.id}`,
          acousticAnchorId: sourceId, layer: this.layer,
        });
        scope.defer(() => disconnectSourceRenderer(renderer));
        source.connect(effectInput);
        scope.defer(() => { try { source.disconnect(effectInput); } catch { /* Already detached. */ } });
        const stages = resolveEffectChain(item.params.emitEffects, item.params.emitEffect, item.params.emitEffectValue);
        const effectRuntime = connectEffectStages(audioCtx, effectInput, sourceRendererInput(renderer.gain), stages);
        scope.defer(() => disconnectEffectRuntime(effectRuntime));
        const initialRates = resolveEmitRates(item);
        adapter.setRate(managed || streaming ? 1 : initialRates.playbackRate, initialRates.preservePitch);
        const initialDelaySeconds = resolveEmitInitialDelaySeconds(item);
        const loopDelaySeconds = resolveEmitLoopDelaySeconds(item);
        element.loop = !managed && !streaming && loopDelaySeconds <= 0;
        const receivedAt = item.soundPlaybackReceivedAt ?? performance.now();
        const timelineSync = synchronizedRecording ? (rate: number, initialDelay: number, loopDelay: number) => {
          if (!Number.isFinite(element.duration) || element.duration <= 0) return false;
          const position = emitterTimelinePosition(
            playback.elapsedMs,
            Math.max(0, performance.now() - receivedAt),
            initialDelay,
            element.duration,
            rate,
            loopDelay,
          );
          if (!position) return false;
          if (position.kind === 'gap') {
            element.pause();
            this.nextEmitStartAtMs.set(item.id, Date.now() + position.waitSeconds * 1000);
            return false;
          }
          const target = Math.min(position.mediaSeconds, Math.max(0, element.duration - 0.01));
          this.nextEmitStartAtMs.delete(item.id);
          if (Math.abs(element.currentTime - target) >= 0.2) {
            try { element.currentTime = target; } catch { /* Metadata may not be seekable yet. */ }
          }
          return true;
        } : undefined;
        const onEnded = () => {
          const current = this.outputs.get(item.id);
          if (!current || current.element !== element) return;
          if (managed) {
            // Recordings advance on the grid clock. A live stream can reconnect locally.
            if (streaming) this.tryStartEmitPlayback(item.id, element);
            return;
          }
          if (current.timelineSync) {
            current.timelineSync(current.timelineRate, current.timelineInitialDelay, current.timelineLoopDelay);
            this.tryStartEmitPlayback(item.id, element);
            return;
          }
          if (current.loopDelaySeconds <= 0) this.nextEmitStartAtMs.delete(item.id);
          else this.nextEmitStartAtMs.set(item.id, Date.now() + current.loopDelaySeconds * 1000);
          this.tryStartEmitPlayback(item.id, element);
        };
        const onPlaying = () => {
          const current = this.outputs.get(item.id);
          timelineSync?.(current?.timelineRate ?? initialRates.playbackRate,
            current?.timelineInitialDelay ?? initialDelaySeconds,
            current?.timelineLoopDelay ?? loopDelaySeconds);
          this.tryStartEmitPlayback(item.id, element);
        };
        element.addEventListener('ended', onEnded);
        scope.defer(() => element.removeEventListener('ended', onEnded));
        if (synchronizedRecording) {
          element.addEventListener('playing', onPlaying);
          scope.defer(() => element.removeEventListener('playing', onPlaying));
        }
        const output: EmitOutput = {
          ...renderer, adapter, soundUrl, sourceKey, element, onEnded, onPlaying, releasePlayhead,
          effectInput, effectRuntime, effectKey: JSON.stringify(stages), initialDelaySeconds, loopDelaySeconds,
          timelineSync, timelineReady: true, timelineRate: initialRates.playbackRate,
          timelineInitialDelay: initialDelaySeconds, timelineLoopDelay: loopDelaySeconds,
        };
        scope.commit();
        return { output, managed, streaming };
      });
    } catch (error) {
      audioDiagnostics.report({ sourceId, resource: soundUrl, kind: 'playback', detail: String(error) });
      return null;
    }
  }

  updateSpatialAudio(items: ReadonlyMap<string, WorldItem>, playerPosition: { x: number; y: number; z: number }): void {
    if (!this.layerEnabled) return;
    const audioCtx = this.audio.context;
    if (!audioCtx) return;

    for (const [itemId, output] of this.outputs.entries()) {
      const item = items.get(itemId);
      if (!item || !this.ownsPlayback(item)) {
        renderSource(output, audioCtx, null, { gain: 1, lowpassHz: 20_000 }, 0.05 / 3);
        continue;
      }
      const stages = resolveEffectChain(item.params.emitEffects, item.params.emitEffect, item.params.emitEffectValue);
      updateSourceEffects(output, audioCtx, stages);
      const managed = item.soundPlayback?.kind === 'playlist';
      const streaming = (item.soundPlayback?.entryKind ?? item.soundPlayback?.kind) === 'stream';
      const nextRates = resolveEmitRates(item);
      const nextInitialDelay = resolveEmitInitialDelaySeconds(item);
      output.initialDelaySeconds = nextInitialDelay;
      const nextLoopDelaySeconds = resolveEmitLoopDelaySeconds(item);
      output.loopDelaySeconds = nextLoopDelaySeconds;
      const shouldLoop = !managed && !streaming && nextLoopDelaySeconds <= 0;
      if (output.element.loop !== shouldLoop) {
        output.element.loop = shouldLoop;
        if (shouldLoop) {
          // Returning to native loop mode should clear delayed restart scheduling.
          this.nextEmitStartAtMs.delete(itemId);
          this.tryStartEmitPlayback(itemId, output.element);
        }
      }
      output.adapter.setRate(managed || streaming ? 1 : nextRates.playbackRate, nextRates.preservePitch);
      if (output.timelineSync && (
        Math.abs(output.timelineRate - nextRates.playbackRate) > 0.001
        || output.timelineInitialDelay !== nextInitialDelay
        || output.timelineLoopDelay !== nextLoopDelaySeconds
      )) {
        output.timelineRate = nextRates.playbackRate;
        output.timelineInitialDelay = nextInitialDelay;
        output.timelineLoopDelay = nextLoopDelaySeconds;
        output.timelineSync(output.timelineRate, output.timelineInitialDelay, output.timelineLoopDelay);
      }
      const spatialConfig = this.getSpatialConfig(item);
      const acoustic = normalizeAcousticMix(this.getAcousticMix(item));
      const acousticGain = acoustic.gain;

      const sourcePosition = resolveWorldItemSourcePosition(item, playerPosition.z, playerPosition.x, playerPosition.y, acoustic.position);
      setEffectDistance(output.effectRuntime, Math.hypot(
        sourcePosition.x - playerPosition.x, sourcePosition.y - playerPosition.y, sourcePosition.z - playerPosition.z,
      ));
      const mix = acousticGain > 0 ? resolveSpatialMix({
        dx: sourcePosition.x - playerPosition.x,
        dy: sourcePosition.y - playerPosition.y,
        dz: sourcePosition.z - playerPosition.z,
        range: playbackRange(spatialConfig.range),
        baseGain: ITEM_EMIT_BASE_GAIN,
        nearFieldDistance: 1,
        nearFieldGain: 1,
        directional: {
          enabled: spatialConfig.directional,
          facingDeg: spatialConfig.facingDeg,
          coneDeg: 120,
          rearGain: 0.4,
        },
      }) : null;
      const emitVolume = volumePercentToGain(item.params.emitVolume, 100) * (item.soundPlayback?.gain ?? 1);
      const scaledMix = mix ? { ...mix, gain: mix.gain * emitVolume } : null;
      renderSource(output, audioCtx, scaledMix, acoustic, undefined, sourcePosition);
      if (this.nextEmitStartAtMs.has(itemId)) this.tryStartEmitPlayback(itemId, output.element);
    }
  }

  private shouldKeepRuntime(
    item: WorldItem,
    listener: { x: number; y: number; z: number },
    currentlyActive: boolean,
  ): boolean {
    const baseRange = playbackRange(this.getSpatialConfig(item).range);
    const threshold = baseRange + (currentlyActive ? UNSUBSCRIBE_HYSTERESIS_SQUARES : SUBSCRIBE_PRELOAD_SQUARES);
    return itemInListenerRange(item, listener, threshold);
  }

  private tryStartEmitPlayback(itemId: string, element: HTMLAudioElement): void {
    if (this.outputs.get(itemId)?.timelineReady === false) return;
    if (!element.paused) {
      this.nextEmitStartAtMs.delete(itemId);
      return;
    }
    if (this.pendingEmitStarts.has(itemId)) {
      return;
    }
    const now = Date.now();
    const retryAt = this.nextEmitStartAtMs.get(itemId) ?? 0;
    if (now < retryAt) {
      this.audio.requestSpatialUpdate?.(retryAt - now);
      return;
    }
    this.pendingEmitStarts.add(itemId);
    if (element.error) {
      try {
        element.load();
      } catch {
        // Ignore stale media reload failures.
      }
    }
    if (element.ended || (Number.isFinite(element.duration) && element.duration > 0 && element.currentTime >= element.duration - 0.01)) {
      try {
        this.outputs.get(itemId)?.adapter.seek(0);
      } catch {
        // Ignore reset failures for streams/seeking-restricted media.
      }
    }
    const adapter = this.outputs.get(itemId)?.adapter;
    if (!adapter) { this.pendingEmitStarts.delete(itemId); return; }
    void adapter
      .play()
      .then(() => {
        if (this.outputs.get(itemId)?.element !== element) return;
        this.pendingEmitStarts.delete(itemId);
        this.nextEmitStartAtMs.delete(itemId);
        this.emitStartFailureCount.delete(itemId);
      })
      .catch(() => {
        if (this.outputs.get(itemId)?.element !== element) return;
        this.pendingEmitStarts.delete(itemId);
        audioDiagnostics.report({ sourceId: `item:${itemId}`, resource: element.src, kind: 'playback' });
        const failures = (this.emitStartFailureCount.get(itemId) ?? 0) + 1;
        if (failures === 1) this.reportFailure(itemId);
        const cooldown = failures >= STREAM_PLAY_MAX_RETRIES;
        const delay = cooldown ? STREAM_PLAY_RESET_COOLDOWN_MS : STREAM_PLAY_RETRY_MS;
        this.emitStartFailureCount.set(itemId, cooldown ? 0 : failures);
        this.nextEmitStartAtMs.set(itemId, Date.now() + delay);
        this.audio.requestSpatialUpdate?.(delay);
      });
  }
}
