import { audioDiagnostics } from './diagnostics';
import { sourceRendererInput, createSourceRenderer, disconnectSourceRenderer, updateRendererEnvironments } from './sourceRenderer';
import { hearingRadius, type WorldItem } from '../state/gameState';
import { connectEffectStages, disconnectEffectRuntime, resolveEffectChain, setEffectDistance, type EffectRuntime, type EffectStage } from './effects';
import { AudioEngine } from './audioEngine';
import { freshRadioPlaybackUrl } from './mediaUrl';
import {
  applySpatialMixToNodes,
  resolveSpatialMix,
} from './spatial';
import { volumePercentToGain } from './volume';
import { applyAcousticLowpass, normalizeAcousticMix, type AcousticMix } from './acoustics';
import { playbackSourceKey, resolveItemEmitSound, seekToPlaylistPlayhead } from './itemSoundSource';
import { itemInListenerRange, resolveWorldItemSourcePosition } from './worldItemPosition';

export const RADIO_CHANNEL_OPTIONS = ['stereo', 'mono', 'left', 'right'] as const;
export type RadioChannelMode = (typeof RADIO_CHANNEL_OPTIONS)[number];

type SharedRadioSource = {
  sourceKey: string;
  element: HTMLAudioElement;
  source: MediaElementAudioSourceNode;
  refCount: number;
  finiteSelection: boolean;
  stallTimer?: number;
  cleanupListeners: () => void;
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
  const sourceInput = audioCtx.createGain();
  sourceInput.gain.value = 1;

  if (channel === 'stereo') {
    sharedSource.connect(sourceInput);
    sourceInput.connect(destination);
    return {
      sourceInput,
      channelSplitter: null,
      channelMerger: null,
      channelLeftGain: null,
      channelRightGain: null,
    };
  }

  const splitter = audioCtx.createChannelSplitter(2);
  const merger = audioCtx.createChannelMerger(1);
  sharedSource.connect(splitter);

  let leftGain: GainNode | null = null;
  let rightGain: GainNode | null = null;
  if (channel === 'mono') {
    leftGain = audioCtx.createGain();
    rightGain = audioCtx.createGain();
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
  private listenerPositions: Array<{ x: number; y: number; z: number }> = [];

  constructor(
    private readonly audio: AudioEngine,
    private readonly getSpatialConfig: (item: WorldItem) => RadioSpatialConfig,
    private readonly getAcousticMix: (item: WorldItem) => AcousticMix = () => ({ gain: 1, lowpassHz: 20_000 }),
    private readonly isAcousticallyReachable: (item: WorldItem) => boolean = () => true,
    private readonly resolveSoundUrl: (sound: string) => string = (sound) => sound,
    private readonly reportFailure: (itemId: string) => void = () => {},
  ) {}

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
    output.effectInput.disconnect();
    disconnectEffectRuntime(output.effectRuntime);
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

  async setLayerEnabled(
    enabled: boolean,
    items: Iterable<WorldItem>,
    listenerPosition: { x: number; y: number; z: number } | null = null,
  ): Promise<void> {
    this.layerEnabled = enabled;
    this.listenerPositions = listenerPosition ? [{ ...listenerPosition }] : [];
    if (!enabled) {
      this.cleanupAll();
      return;
    }
    await this.sync(items, this.listenerPositions);
  }

  async sync(
    items: Iterable<WorldItem>,
    listenerPositions: Array<{ x: number; y: number; z: number }> | { x: number; y: number; z: number } | null = null,
  ): Promise<void> {
    if (!this.layerEnabled) {
      this.cleanupAll();
      return;
    }
    if (Array.isArray(listenerPositions)) {
      this.listenerPositions = listenerPositions.map((listener) => ({ ...listener }));
    } else if (listenerPositions) {
      this.listenerPositions = [{ ...listenerPositions }];
    }
    const listeners = this.listenerPositions;
    const generation = this.generation;
    const validIds = new Set<string>();
    for (const item of items) {
      if (item.type !== 'radio_station') continue;
      validIds.add(item.id);
      if (!this.shouldKeepRuntime(item, listeners, this.itemRadioOutputs.has(item.id))) {
        this.cleanup(item.id);
        continue;
      }
      await this.ensureRuntime(item, generation);
      if (generation !== this.generation) return;
    }
    for (const id of Array.from(this.itemRadioOutputs.keys())) {
      if (!validIds.has(id)) {
        this.cleanup(id);
      }
    }
  }

  updateSpatialAudio(items: Map<string, WorldItem>, playerPosition: { x: number; y: number; z: number }): void {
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
        output.gain.gain.linearRampToValueAtTime(0, audioCtx.currentTime + 0.05);
        continue;
      }
      const spatialConfig = this.getSpatialConfig(item);
      const acoustic = normalizeAcousticMix(this.getAcousticMix(item));
      const acousticGain = acoustic.gain;
      applyAcousticLowpass(audioCtx, output.occlusionFilter, acoustic.lowpassHz);
      const sourcePosition = resolveWorldItemSourcePosition(item, playerPosition.z, playerPosition.x, playerPosition.y);
      updateRendererEnvironments(output, sourcePosition, playerPosition);
      setEffectDistance(output.effectRuntime, Math.hypot(
        sourcePosition.x - playerPosition.x, sourcePosition.y - playerPosition.y, sourcePosition.z - playerPosition.z,
      ));
      const mix = acousticGain > 0 ? resolveSpatialMix({
        dx: sourcePosition.x - playerPosition.x,
        dy: sourcePosition.y - playerPosition.y,
        dz: sourcePosition.z - playerPosition.z,
        range: Math.max(1, spatialConfig.range || hearingRadius),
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
      const transmittedMix = mix ? { ...mix, gain: mix.gain * acousticGain } : null;
      const isAudible = transmittedMix !== null && transmittedMix.gain > 0;
      if (isAudible && !output.wasAudible) {
        this.nextSharedStartAtMs.delete(output.sourceKey);
        this.sharedStartFailureCount.delete(output.sourceKey);
      }
      output.wasAudible = isAudible;
      const shared = this.sharedRadioSources.get(output.sourceKey);
      if (shared) {
        this.tryStartSharedPlayback(shared);
      }
      applySpatialMixToNodes({
        audioCtx,
        gainNode: output.gain,
        pannerNode: output.panner,
        mix: transmittedMix,
        transition: 'target',
      });
    }
  }

  private applyEffects(
    output: ItemRadioOutput,
    audioCtx: AudioContext,
    stages: EffectStage[],
  ): void {
    const key = JSON.stringify(stages);
    if (output.effectKey === key) return;
    output.effectInput.disconnect();
    disconnectEffectRuntime(output.effectRuntime);
    output.effectRuntime = connectEffectStages(audioCtx, output.effectInput, sourceRendererInput(output.gain), stages);
    output.effectKey = key;
  }

  private releaseSharedSource(sourceKey: string): void {
    const shared = this.sharedRadioSources.get(sourceKey);
    if (!shared) return;
    shared.refCount -= 1;
    if (shared.refCount > 0) return;
    this.sharedRadioSources.delete(sourceKey);
    this.clearStall(shared);
    shared.cleanupListeners();
    shared.element.pause();
    shared.element.src = '';
    shared.source.disconnect();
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
    const element = new Audio();
    element.crossOrigin = 'anonymous';
    const sequence = item.soundPlayback?.sequence;
    element.loop = sequence == null;
    element.preload = 'none';
    const recording = (item.soundPlayback?.entryKind ?? item.soundPlayback?.kind) === 'recording';
    element.src = recording ? url : freshRadioPlaybackUrl(url);
    const releasePlayhead = seekToPlaylistPlayhead(element, item);
    const source = audioCtx.createMediaElementSource(element);
    const shared: SharedRadioSource = {
      sourceKey,
      element,
      source,
      refCount: 1,
      finiteSelection: recording && sequence != null,
      cleanupListeners: () => {
        releasePlayhead();
        element.removeEventListener('waiting', waitForStream);
        element.removeEventListener('playing', streamContinues);
        element.removeEventListener('error', streamFailed);
        element.removeEventListener('ended', streamFailed);
      },
    };
    const streamContinues = () => this.clearStall(shared);
    const streamFailed = () => this.resetStalledStream(shared);
    const waitForStream = () => {
      if (shared.stallTimer !== undefined || this.pendingSharedStarts.has(sourceKey)) return;
      shared.stallTimer = window.setTimeout(streamFailed, STREAM_PLAY_START_TIMEOUT_MS);
    };
    if (!recording) {
      element.addEventListener('waiting', waitForStream);
      element.addEventListener('playing', streamContinues);
      element.addEventListener('error', streamFailed);
      element.addEventListener('ended', streamFailed);
    }
    this.sharedRadioSources.set(sourceKey, shared);
    this.tryStartSharedPlayback(shared);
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
    shared.element.pause();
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
        shared.element.pause();
        shared.element.load();
      } catch {
        // Ignore stale media reset failures.
      }
      this.recordSharedStartFailure(shared.sourceKey);
    }, STREAM_PLAY_START_TIMEOUT_MS);
    this.sharedStartTimeouts.set(shared.sourceKey, timeoutId);
    void shared.element
      .play()
      .then(() => {
        if (this.sharedStartAttemptIds.get(shared.sourceKey) !== attemptId) return;
        this.nextSharedStartAtMs.delete(shared.sourceKey);
        this.sharedStartFailureCount.delete(shared.sourceKey);
      })
      .catch(() => {
        if (this.sharedStartAttemptIds.get(shared.sourceKey) !== attemptId) return;
        this.recordSharedStartFailure(shared.sourceKey);
      })
      .finally(() => {
        if (this.sharedStartAttemptIds.get(shared.sourceKey) !== attemptId) return;
        this.clearSharedStartAttempt(shared.sourceKey);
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
    if (failures >= STREAM_PLAY_MAX_RETRIES) {
      this.sharedStartFailureCount.set(sourceKey, 0);
      this.nextSharedStartAtMs.set(sourceKey, Date.now() + STREAM_PLAY_RESET_COOLDOWN_MS);
      return;
    }
    this.sharedStartFailureCount.set(sourceKey, failures);
    this.nextSharedStartAtMs.set(sourceKey, Date.now() + STREAM_PLAY_RETRY_MS);
  }

  private async ensureRuntime(item: WorldItem, generation: number): Promise<void> {
    const sound = resolveItemEmitSound(item);
    if (!sound) {
      this.cleanup(item.id);
      return;
    }
    await this.audio.ensureContext();
    if (!this.layerEnabled || generation !== this.generation) return;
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

    const shared = this.getOrCreateSharedSource(sourceKey, soundUrl, item);
    if (!shared) return;

    const { gain, occlusionFilter, panner } = createSourceRenderer(
      audioCtx, this.audio.getOutputDestinationNode() ?? audioCtx.destination, 'item',
      { id: `item:${item.id}:radio`, ownerId: item.id, assetId: soundUrl, timelineId: sourceKey, layer: 'media' },
    );
    const effectInput = audioCtx.createGain();
    const channelSource = connectRadioChannelSource(audioCtx, shared.source, channel, effectInput);
    const stages = resolveEffectChain(item.params.emitEffects, item.params.mediaEffect, item.params.mediaEffectValue);
    const effectRuntime = connectEffectStages(audioCtx, effectInput, sourceRendererInput(gain), stages);
    this.itemRadioOutputs.set(item.id, {
      sourceKey,
      channel,
      sharedSource: shared.source,
      sourceInput: channelSource.sourceInput,
      channelSplitter: channelSource.channelSplitter,
      channelMerger: channelSource.channelMerger,
      channelLeftGain: channelSource.channelLeftGain,
      channelRightGain: channelSource.channelRightGain,
      effectInput,
      effectRuntime,
      effectKey: JSON.stringify(stages),
      gain,
      occlusionFilter,
      panner,
      wasAudible: false,
    });
  }

  private shouldKeepRuntime(
    item: WorldItem,
    listenerPositions: Array<{ x: number; y: number; z: number }>,
    currentlyActive: boolean,
  ): boolean {
    const sound = resolveItemEmitSound(item);
    if (!sound || item.params.enabled === false || listenerPositions.length === 0) {
      return false;
    }
    if (!this.isAcousticallyReachable(item)) return false;
    const spatialConfig = this.getSpatialConfig(item);
    const baseRange = Math.max(1, spatialConfig.range || hearingRadius);
    const threshold = baseRange + (currentlyActive ? UNSUBSCRIBE_HYSTERESIS_SQUARES : SUBSCRIBE_PRELOAD_SQUARES);
    return listenerPositions.some((listener) => itemInListenerRange(item, listener, threshold));
  }
}
