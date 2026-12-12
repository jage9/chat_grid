import { itemAudioId } from '../../../audio/worldAudioIdentity';
import { createMediaAdapter, type MediaAdapter } from '../../../audio/mediaAdapter';
import { updateSourceEffects, disconnectSourceEffects } from '../../../audio/sourceEffects';
import { audioDiagnostics } from '../../../audio/diagnostics';
import { withAudioResources, type AudioResourceScope } from '../../../audio/audioResources';
import { ownSourceRenderer, renderSource, sourceRendererInput, createSourceRenderer, disconnectSourceRenderer, } from '../../../audio/sourceRenderer';
import type { WorldItem } from '../../../state/gameState';
import { connectEffectStages, disconnectEffectRuntime, resolveEffectChain, setEffectDistance, type EffectRuntime, type EffectStage } from '../../../audio/effects';
import type { AudioEngine } from '../../../audio/audioEngine';
import { freshRadioPlaybackUrl } from '../../../audio/mediaUrl';
import {
  resolveSpatialMix,
} from '../../../audio/spatial';
import { volumePercentToGain } from '../../../audio/volume';
import { normalizeAcousticMix, type AcousticMix } from '../../../audio/acoustics';
import { playbackSourceKey, resolveItemEmitSound, seekToPlaylistPlayhead } from '../../../audio/itemSoundSource';
import { audioAdmissionBounds, itemInListenerRange, playbackRange, resolveWorldItemSourcePosition } from '../../../audio/worldItemPosition';

export const RADIO_CHANNEL_OPTIONS = ['stereo', 'mono', 'left', 'right'] as const;
export type RadioChannelMode = (typeof RADIO_CHANNEL_OPTIONS)[number];

type SharedRadioSource = {
  adapter: MediaAdapter;
  sourceKey: string;
  element: HTMLAudioElement;
  source: MediaElementAudioSourceNode;
  refCount: number;
  finiteSelection: boolean;
  stallTimer?: number;
  release: () => void;
};

type ItemRadioOutput = {
  sourceKey: string;
  channel: RadioChannelMode;
  sharedSource: MediaElementAudioSourceNode;
  sourceInput: GainNode;
  channelSplitter: ChannelSplitterNode | null;
  channelMerger: ChannelMergerNode | null;
  channelLeftGain: GainNode | null;
  channelRightGain: GainNode | null;
  effectInput: GainNode;
  effectRuntime: EffectRuntime | null;
  effectKey: string;
  gain: GainNode;
  occlusionFilter: BiquadFilterNode;
  panner: PannerNode;
  wasAudible: boolean;
};

export function normalizeRadioChannel(channel: unknown): RadioChannelMode {
  if (typeof channel !== 'string') return 'stereo';
  const normalized = channel.trim().toLowerCase() as RadioChannelMode;
  return (RADIO_CHANNEL_OPTIONS as readonly string[]).includes(normalized) ? normalized : 'stereo';
}

/** Connects a shared radio media source according to channel mode. */
function connectRadioChannelSource(
  scope: AudioResourceScope,
  audioCtx: AudioContext,
  sharedSource: MediaElementAudioSourceNode,
  channel: RadioChannelMode,
  destination: GainNode,
): {
  sourceInput: GainNode;
  channelSplitter: ChannelSplitterNode | null;
  channelMerger: ChannelMergerNode | null;
  channelLeftGain: GainNode | null;
  channelRightGain: GainNode | null;
} {
  const sourceInput = scope.node(audioCtx.createGain());
  sourceInput.gain.value = 1;

  if (channel === 'stereo') {
    scope.connect(sharedSource, sourceInput);
    sourceInput.connect(destination);
    return {
      sourceInput,
      channelSplitter: null,
      channelMerger: null,
      channelLeftGain: null,
      channelRightGain: null,
    };
  }

  const splitter = scope.node(audioCtx.createChannelSplitter(2));
  const merger = scope.node(audioCtx.createChannelMerger(1));
  scope.connect(sharedSource, splitter);

  let leftGain: GainNode | null = null;
  let rightGain: GainNode | null = null;
  if (channel === 'mono') {
    leftGain = scope.node(audioCtx.createGain());
    rightGain = scope.node(audioCtx.createGain());
    leftGain.gain.value = 0.5;
    rightGain.gain.value = 0.5;
    splitter.connect(leftGain, 0);
    splitter.connect(rightGain, 1);
    leftGain.connect(merger, 0, 0);
    rightGain.connect(merger, 0, 0);
  } else if (channel === 'left') {
    splitter.connect(merger, 0, 0);
  } else {
    splitter.connect(merger, 1, 0);
  }

  merger.connect(sourceInput);
  sourceInput.connect(destination);
  return {
    sourceInput,
    channelSplitter: splitter,
    channelMerger: merger,
    channelLeftGain: leftGain,
    channelRightGain: rightGain,
  };
}

type RadioSpatialConfig = {
  range: number;
  directional: boolean;
  facingDeg: number;
};

const SUBSCRIBE_PRELOAD_SQUARES = 5;
const UNSUBSCRIBE_HYSTERESIS_SQUARES = 8;
const STREAM_PLAY_RETRY_MS = 5000;
const STREAM_PLAY_MAX_RETRIES = 6;
const STREAM_PLAY_RESET_COOLDOWN_MS = 60000;
const STREAM_PLAY_START_TIMEOUT_MS = 15000;

export class RadioStationRuntime {
  private readonly sharedRadioSources = new Map<string, SharedRadioSource>();
  private readonly itemRadioOutputs = new Map<string, ItemRadioOutput>();
  private readonly pendingSharedStarts = new Set<string>();
  private readonly nextSharedStartAtMs = new Map<string, number>();
  private readonly sharedStartFailureCount = new Map<string, number>();
  private readonly sharedStartAttemptIds = new Map<string, number>();
  private readonly sharedStartTimeouts = new Map<string, number>();
  private nextSharedStartAttemptId = 0;
  private layerEnabled = true;
  private generation = 0;

  constructor(
    private readonly audio: Pick<AudioEngine, 'context' | 'ensureContext' | 'getOutputDestinationNode' | 'requestSpatialUpdate'>,
    private readonly getSpatialConfig: (item: WorldItem) => RadioSpatialConfig,
    private readonly getAcousticMix: (item: WorldItem) => AcousticMix = () => ({ gain: 1, lowpassHz: 20_000 }),
    private readonly resolveSoundUrl: (sound: string) => string = (sound) => sound,
    private readonly reportFailure: (itemId: string) => void = () => {},
  ) {}

  admissionBounds(item: WorldItem) {
    if (item.type !== 'radio_station' || item.params.enabled === false || !resolveItemEmitSound(item)) return;
    return audioAdmissionBounds(item, playbackRange(this.getSpatialConfig(item).range) + SUBSCRIBE_PRELOAD_SQUARES);
  }

  activeItemIds(): Iterable<string> { return this.itemRadioOutputs.keys(); }

  cleanup(itemId: string): void {
    const output = this.itemRadioOutputs.get(itemId);
    if (!output) return;
    if (output.channelSplitter) {
      try {
        output.sharedSource.disconnect(output.channelSplitter);
      } catch {
        // Ignore stale graph disconnects.
      }
    } else {
      try {
        output.sharedSource.disconnect(output.sourceInput);
      } catch {
        // Ignore stale graph disconnects.
      }
    }
    output.channelLeftGain?.disconnect();
    output.channelRightGain?.disconnect();
    output.channelSplitter?.disconnect();
    output.channelMerger?.disconnect();
    output.sourceInput.disconnect();
    disconnectSourceEffects(output);
    disconnectSourceRenderer(output);
    this.itemRadioOutputs.delete(itemId);
    this.releaseSharedSource(output.sourceKey);
  }

  /** Retry the current source on this listener without changing the radio. */
  retry(itemId: string): void {
    const output = this.itemRadioOutputs.get(itemId);
    const shared = output && this.sharedRadioSources.get(output.sourceKey);
    if (!shared) return;
    this.nextSharedStartAtMs.delete(shared.sourceKey);
    this.sharedStartFailureCount.delete(shared.sourceKey);
    this.tryStartSharedPlayback(shared);
  }

  /** Offer a local retry when the source is waiting after a failed attempt. */
  canRetry(itemId: string): boolean {
    const output = this.itemRadioOutputs.get(itemId);
    return !!output && this.nextSharedStartAtMs.has(output.sourceKey);
  }

  cleanupAll(): void {
    this.generation += 1;
    for (const id of Array.from(this.itemRadioOutputs.keys())) {
      this.cleanup(id);
    }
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
    let added = false;
    for (const item of items) {
      if (item.type !== 'radio_station') continue;
      validIds.add(item.id);
      if (!prepared(item) && !this.shouldKeepRuntime(item, listener, this.itemRadioOutputs.has(item.id))) {
        this.cleanup(item.id);
        continue;
      }
      const previous = this.itemRadioOutputs.get(item.id);
      await this.ensureRuntime(item, generation, isCurrentItem);
      const current = this.itemRadioOutputs.get(item.id);
      if (current && current !== previous) added = true;
      if (generation !== this.generation) return;
    }
    for (const id of Array.from(this.itemRadioOutputs.keys())) {
      if (!validIds.has(id)) {
        this.cleanup(id);
      }
    }
    if (added) this.audio.requestSpatialUpdate?.();
  }

  updateSpatialAudio(items: ReadonlyMap<string, WorldItem>, playerPosition: { x: number; y: number; z: number }): void {
    if (!this.layerEnabled) return;
    const audioCtx = this.audio.context;
    if (!audioCtx) return;
    for (const [itemId, output] of this.itemRadioOutputs.entries()) {
      const item = items.get(itemId);
      if (!item || item.type !== 'radio_station') {
        this.cleanup(itemId);
        continue;
      }
      const sound = resolveItemEmitSound(item);
      const enabled = item.params.enabled !== false;
      const normalizedVolume = volumePercentToGain(item.params.emitVolume, 50);
      const stages = resolveEffectChain(item.params.emitEffects, item.params.mediaEffect, item.params.mediaEffectValue);
      this.applyEffects(output, audioCtx, stages);
      if (!sound || !enabled) {
        renderSource(output, audioCtx, null, { gain: 1, lowpassHz: 20_000 }, 0.05 / 3);
        continue;
      }
      const spatialConfig = this.getSpatialConfig(item);
      const acoustic = normalizeAcousticMix(this.getAcousticMix(item));
      const acousticGain = acoustic.gain;

      const sourcePosition = resolveWorldItemSourcePosition(item, playerPosition.z, playerPosition.x, playerPosition.y);
      setEffectDistance(output.effectRuntime, Math.hypot(
        sourcePosition.x - playerPosition.x, sourcePosition.y - playerPosition.y, sourcePosition.z - playerPosition.z,
      ));
      const mix = acousticGain > 0 ? resolveSpatialMix({
        dx: sourcePosition.x - playerPosition.x,
        dy: sourcePosition.y - playerPosition.y,
        dz: sourcePosition.z - playerPosition.z,
        range: playbackRange(spatialConfig.range),
        baseGain: normalizedVolume,
        nearFieldDistance: 1,
        nearFieldGain: 1,
        nearFieldCenterPan: true,
        directional: {
          enabled: spatialConfig.directional,
          facingDeg: spatialConfig.facingDeg,
          coneDeg: 120,
          rearGain: 0.4,
        },
      }) : null;
      const transmittedMix = renderSource(output, audioCtx, mix, acoustic, undefined, sourcePosition);
      const isAudible = transmittedMix !== null && transmittedMix.gain > 0;
      const retry = this.nextSharedStartAtMs.has(output.sourceKey);
      if (isAudible && !output.wasAudible) {
        this.nextSharedStartAtMs.delete(output.sourceKey);
        this.sharedStartFailureCount.delete(output.sourceKey);
      }
      output.wasAudible = isAudible;
      const shared = this.sharedRadioSources.get(output.sourceKey);
      if (shared && retry) this.tryStartSharedPlayback(shared);

    }
  }

  private applyEffects(
    output: ItemRadioOutput,
    audioCtx: AudioContext,
    stages: EffectStage[],
  ): void {
    updateSourceEffects(output, audioCtx, stages);
  }

  private releaseSharedSource(sourceKey: string): void {
    const shared = this.sharedRadioSources.get(sourceKey);
    if (!shared) return;
    shared.refCount -= 1;
    if (shared.refCount > 0) return;
    this.sharedRadioSources.delete(sourceKey);
    this.clearStall(shared);
    shared.release();
    this.pendingSharedStarts.delete(sourceKey);
    this.nextSharedStartAtMs.delete(sourceKey);
    this.sharedStartFailureCount.delete(sourceKey);
    this.clearSharedStartAttempt(sourceKey);
  }

  private getOrCreateSharedSource(sourceKey: string, url: string, item: WorldItem): SharedRadioSource | null {
    const existing = this.sharedRadioSources.get(sourceKey);
    if (existing) {
      existing.refCount += 1;
      return existing;
    }
    const audioCtx = this.audio.context;
    if (!audioCtx) return null;
    const shared: SharedRadioSource = withAudioResources(`item:${item.id}:radio`, scope => {
      const sequence = item.soundPlayback?.sequence;
      const recording = (item.soundPlayback?.entryKind ?? item.soundPlayback?.kind) === 'recording';
      const adapter = createMediaAdapter(audioCtx, recording ? url : freshRadioPlaybackUrl(url), { loop: sequence == null });
      scope.defer(adapter.dispose);
      const { element, source } = adapter;
      scope.defer(seekToPlaylistPlayhead(element, item));
      const streamContinues = () => this.clearStall(shared);
      const streamFailed = () => this.resetStalledStream(shared);
      const waitForStream = () => {
        if (shared.stallTimer !== undefined || this.pendingSharedStarts.has(sourceKey)) return;
        shared.stallTimer = window.setTimeout(streamFailed, STREAM_PLAY_START_TIMEOUT_MS);
      };
      if (!recording) {
        for (const [event, handler] of [['waiting', waitForStream], ['playing', streamContinues], ['error', streamFailed], ['ended', streamFailed]] as const) {
          element.addEventListener(event, handler);
          scope.defer(() => element.removeEventListener(event, handler));
        }
      }
      return { adapter, sourceKey, element, source, refCount: 1, finiteSelection: recording && sequence != null, release: scope.commit() };
    });
    this.sharedRadioSources.set(sourceKey, shared);
    return shared;
  }

  private clearStall(shared: SharedRadioSource): void {
    if (shared.stallTimer === undefined) return;
    window.clearTimeout(shared.stallTimer);
    shared.stallTimer = undefined;
  }

  private resetStalledStream(shared: SharedRadioSource): void {
    this.clearStall(shared);
    if (this.sharedRadioSources.get(shared.sourceKey) !== shared || this.pendingSharedStarts.has(shared.sourceKey)) return;
    if (this.nextSharedStartAtMs.has(shared.sourceKey)) return;
    this.recordSharedStartFailure(shared.sourceKey);
    shared.adapter.pause();
    shared.element.load();
  }

  private tryStartSharedPlayback(shared: SharedRadioSource): void {
    if (shared.element.ended && shared.finiteSelection) return;
    if (!shared.element.paused) {
      this.nextSharedStartAtMs.delete(shared.sourceKey);
      return;
    }
    if (this.pendingSharedStarts.has(shared.sourceKey)) {
      return;
    }
    const now = Date.now();
    const retryAt = this.nextSharedStartAtMs.get(shared.sourceKey) ?? 0;
    if (now < retryAt) {
      this.audio.requestSpatialUpdate?.(retryAt - now);
      return;
    }
    this.pendingSharedStarts.add(shared.sourceKey);
    const attemptId = ++this.nextSharedStartAttemptId;
    this.sharedStartAttemptIds.set(shared.sourceKey, attemptId);
    if (shared.element.error) {
      try {
        shared.element.load();
      } catch {
        // Ignore stale media reload failures.
      }
    }
    const timeoutId = window.setTimeout(() => {
      if (this.sharedStartAttemptIds.get(shared.sourceKey) !== attemptId) return;
      this.clearSharedStartAttempt(shared.sourceKey);
      try {
        shared.adapter.pause();
        shared.element.load();
      } catch {
        // Ignore stale media reset failures.
      }
      this.recordSharedStartFailure(shared.sourceKey);
    }, STREAM_PLAY_START_TIMEOUT_MS);
    this.sharedStartTimeouts.set(shared.sourceKey, timeoutId);
    void shared.adapter
      .play()
      .then(() => {
        if (this.sharedStartAttemptIds.get(shared.sourceKey) !== attemptId) return;
        this.clearSharedStartAttempt(shared.sourceKey);
        this.nextSharedStartAtMs.delete(shared.sourceKey);
        this.sharedStartFailureCount.delete(shared.sourceKey);
      })
      .catch(() => {
        if (this.sharedStartAttemptIds.get(shared.sourceKey) !== attemptId) return;
        this.clearSharedStartAttempt(shared.sourceKey);
        this.recordSharedStartFailure(shared.sourceKey);
      });
  }

  private clearSharedStartAttempt(sourceKey: string): void {
    const timeoutId = this.sharedStartTimeouts.get(sourceKey);
    if (timeoutId !== undefined) {
      window.clearTimeout(timeoutId);
      this.sharedStartTimeouts.delete(sourceKey);
    }
    this.sharedStartAttemptIds.delete(sourceKey);
    this.pendingSharedStarts.delete(sourceKey);
  }

  private recordSharedStartFailure(sourceKey: string): void {
    const failures = (this.sharedStartFailureCount.get(sourceKey) ?? 0) + 1;
    if (failures === 1) {
      for (const [itemId, output] of this.itemRadioOutputs) {
        if (output.sourceKey === sourceKey && output.wasAudible) {
          audioDiagnostics.report({ sourceId: `item:${itemId}`, kind: 'playback', resource: sourceKey });
          this.reportFailure(itemId);
        }
      }
    }
    const cooldown = failures >= STREAM_PLAY_MAX_RETRIES;
    const delay = cooldown ? STREAM_PLAY_RESET_COOLDOWN_MS : STREAM_PLAY_RETRY_MS;
    this.sharedStartFailureCount.set(sourceKey, cooldown ? 0 : failures);
    this.nextSharedStartAtMs.set(sourceKey, Date.now() + delay);
    this.audio.requestSpatialUpdate?.(delay);
  }

  private async ensureRuntime(item: WorldItem, generation: number, isCurrentItem: (item: WorldItem) => boolean): Promise<void> {
    const sound = resolveItemEmitSound(item);
    if (!sound) {
      this.cleanup(item.id);
      return;
    }
    await this.audio.ensureContext();
    if (!this.layerEnabled || generation !== this.generation || !isCurrentItem(item)) return;
    const audioCtx = this.audio.context;
    if (!audioCtx) return;

    const soundUrl = this.resolveSoundUrl(sound);
    const sourceKey = playbackSourceKey(item, soundUrl);
    const channel = normalizeRadioChannel(item.params.mediaChannel);
    const existing = this.itemRadioOutputs.get(item.id);
    if (existing && existing.sourceKey === sourceKey && existing.channel === channel) {
      return;
    }
    if (existing) {
      this.cleanup(item.id);
    }

    const sourceId = `item:${item.id}:radio`;
    try {
      withAudioResources(sourceId, scope => {
        const shouldStart = !this.sharedRadioSources.has(sourceKey);
        const shared = this.getOrCreateSharedSource(sourceKey, soundUrl, item);
        if (!shared) return;
        scope.defer(() => this.releaseSharedSource(sourceKey));
        const renderer = createSourceRenderer(audioCtx, this.audio.getOutputDestinationNode() ?? audioCtx.destination, 'item', {
          id: sourceId, ownerId: item.id, assetId: soundUrl, timelineId: sourceKey, acousticAnchorId: itemAudioId(item.id), layer: 'media',
        });
        scope.defer(() => disconnectSourceRenderer(renderer));
        const effectInput = scope.node(audioCtx.createGain());
        const channelSource = connectRadioChannelSource(scope, audioCtx, shared.source, channel, effectInput);
        const stages = resolveEffectChain(item.params.emitEffects, item.params.mediaEffect, item.params.mediaEffectValue);
        const effectRuntime = connectEffectStages(audioCtx, effectInput, sourceRendererInput(renderer.gain), stages);
        scope.defer(() => disconnectEffectRuntime(effectRuntime));
        const output = { ...renderer, ...channelSource, sourceKey, channel, sharedSource: shared.source,
          effectInput, effectRuntime, effectKey: JSON.stringify(stages), wasAudible: false };
        if (shouldStart) this.tryStartSharedPlayback(shared);
        this.itemRadioOutputs.set(item.id, output);
        ownSourceRenderer(output, () => this.cleanup(item.id));
        scope.commit();
      });
    } catch (error) {
      audioDiagnostics.report({ sourceId, resource: soundUrl, kind: 'playback', detail: String(error) });
    }
  }

  private shouldKeepRuntime(
    item: WorldItem,
    listener: { x: number; y: number; z: number },
    currentlyActive: boolean,
  ): boolean {
    const sound = resolveItemEmitSound(item);
    if (!sound || item.params.enabled === false) {
      return false;
    }
    const baseRange = playbackRange(this.getSpatialConfig(item).range);
    const threshold = baseRange + (currentlyActive ? UNSUBSCRIBE_HYSTERESIS_SQUARES : SUBSCRIBE_PRELOAD_SQUARES);
    return itemInListenerRange(item, listener, threshold);
  }
}
