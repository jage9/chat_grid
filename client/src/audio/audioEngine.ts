import { voiceAudioId } from './worldAudioIdentity';
import type { EnvironmentSelection } from './environmentGraph';
import type { SourceIdentity } from './sourceRegistry';
import { sourceRegistry } from './sourceRegistry';
import { audioDiagnostics } from './diagnostics';
import { createSourceRenderer, disconnectSourceRenderer, sourceRendererInput, sourceRendererTailSeconds, ownSourceRenderer, renderSource, type SourceRenderer } from './sourceRenderer';
import { DecodedAssets } from './decodedAssets';
import { startBufferPlayback } from './bufferPlayback';
import { createAudioElement, createMediaAdapter, type MediaAdapter } from './mediaAdapter';
import { hearingRadius } from '../state/gameState';
import VOICE_PRESENTATION from './voicePresentation.json';
import {
  connectEffectStages,
  type EffectStage,
  disconnectEffectRuntime,

  type EffectRuntime,
} from './effects';
import {
  applySpatialMixToNodes,
  configureSpatialAudio,
  resolveSpatialMix,
  updateSpatialPanner,
  type SpatialMode,
  type SpatialMixResult,
} from './spatial';
import { normalizeAcousticMix, type AcousticMix } from './acoustics';

export type SpatialPeerRuntime = {
  id?: string;
  sourceNode?: MediaStreamAudioSourceNode;
  nickname: string;
  x: number;
  y: number;
  z: number;
  voicePosition?: { x: number; y: number; z: number };
  acousticGain?: number;
  occlusionLowpassHz?: number;
  listenGain?: number;
  preferenceGain?: GainNode;
  voiceMuted?: boolean;
  gain?: GainNode;
  occlusionFilter?: BiquadFilterNode;
  panner?: PannerNode;
  audioElement?: HTMLAudioElement;
};

type SoundSpec = {
  freq: number;
  duration: number;
  type?: OscillatorType;
  gain?: number;
  spatialMix?: SpatialMixResult;
  delay?: number;
};

type OutputMode = 'stereo' | 'mono';
export type SpatialAudioPosition = { x: number; y: number; z: number; acousticZoneId: string; acousticAnchorId?: string };

type SpatialSamplePosition = SpatialAudioPosition & { itemId?: string; environmentSelection?: { sourceEnvironmentId?: string | null; listenerEnvironmentId?: string | null } };

export type SpatialSampleLoop = {
  updateSource: (position: SpatialAudioPosition) => void;
  stop: () => void;
};

export type SpatialTransmissionResolver = (
  source: SpatialAudioPosition,
  listener: SpatialAudioPosition,
) => AcousticMix;
const SAMPLE_FADE_SECONDS = 0.02;
type SpatialSamplePlayback = SpatialSampleLoop & { sourceEnded: Promise<boolean>; finished: Promise<void> };

type ActiveSpatialSampleRuntime = {
  position: SpatialAudioPosition;
  range: number;
  baseGain: number;
  renderer: SourceRenderer;
};

export class AudioEngine {
  private audioCtx: AudioContext | null = null;
  private outputDeviceId = '';
  private masterGainNode: GainNode | null = null;
  private worldGainNode: GainNode | null = null;
  private sfxGainNode: GainNode | null = null;
  private worldTransitionGain = 1;
  private worldTransitionRamp: { from: number; to: number; start: number; end: number } | null = null;
  private readonly decodedAssets = new DecodedAssets();
  private localPlaybackGeneration = 0;
  private worldSampleGeneration = 0;
  private readonly activeSpatialSamples = new Set<ActiveSpatialSampleRuntime>();
  private readonly peerAttachments = new WeakMap<SpatialPeerRuntime, () => void>();
  private readonly spatialUpdaters = new Set<(listener: SpatialAudioPosition) => void>();
  private spatialTransmissionResolver: SpatialTransmissionResolver = () => ({ gain: 1, lowpassHz: 20_000 });

  private outboundEnabled = false;
  private outboundSource: MediaStreamAudioSourceNode | null = null;
  private outboundInputGain: GainNode | null = null;
  private outboundInputGainValue = 1;
  private outboundDestination: MediaStreamAudioDestinationNode | null = null;
  private outboundEffectRuntime: EffectRuntime | null = null;
  private loopbackEnabled = false;
  private loopbackRuntime: EffectRuntime | null = null;
  private localVoice: { stream: MediaStream; source: MediaStreamAudioSourceNode } | null = null;
  private outputMode: OutputMode = 'stereo';
  private spatialMode: SpatialMode = 'standard';
  private facingDeg = 0;
  private masterVolume = 50;
  private voiceLayerEnabled = true;
  private voiceEffects: EffectStage[] = [];
  private activeStage = 0;

  constructor(readonly requestSpatialUpdate?: (delayMs?: number) => void) {}

  async ensureContext(): Promise<void> {
    if (!this.audioCtx) {
      const Ctor =
        window.AudioContext ||
        (window as Window & { webkitAudioContext?: typeof AudioContext }).webkitAudioContext;
      if (!Ctor) return;
      this.audioCtx = new Ctor();
      this.masterGainNode = this.audioCtx.createGain();
      this.setOutputMode(this.outputMode);
      this.masterGainNode.gain.value = this.masterVolume / 100;
      this.masterGainNode.connect(this.audioCtx.destination);
      this.worldGainNode = this.audioCtx.createGain();
      this.worldGainNode.gain.value = this.worldTransitionGain;
      this.worldGainNode.connect(this.masterGainNode);
      this.sfxGainNode = this.audioCtx.createGain();
      this.sfxGainNode.connect(this.masterGainNode);
      // An unavailable saved speaker must not prevent microphone setup or playback.
      await this.setOutputDevice(this.outputDeviceId).catch(() => undefined);
    }
    if (this.audioCtx.state === 'suspended') {
      await this.audioCtx.resume();
    }
  }

  get context(): AudioContext | null {
    return this.audioCtx;
  }

  getOutputDestinationNode(): AudioNode | null {
    return this.worldGainNode ?? this.masterGainNode ?? this.audioCtx?.destination ?? null;
  }

  /** Routes non-positional UI audio around the shared world transition gain. */
  getUiOutputDestinationNode(): AudioNode | null {
    return this.masterGainNode ?? this.audioCtx?.destination ?? null;
  }

  /** Route local media auditions through the shared output device and master gain. */
  /** `gain` scales the media, such as a library sound previewed at its library volume. */
  async createUiMedia(url: string, options: { preload?: 'none' | 'metadata'; signal?: AbortSignal; gain?: number;
    route?: (source: AudioNode, output: AudioNode) => void } = {}): Promise<MediaAdapter | null> {
    await this.ensureContext();
    const context = this.audioCtx;
    const output = this.getUiOutputDestinationNode();
    if (!context || !output || options.signal?.aborted) return null;
    const adapter = createMediaAdapter(context, url, { preload: options.preload, reset: true });
    try {
      if (options.route) options.route(adapter.source, output);
      else if (options.gain !== undefined) {
        const level = context.createGain();
        level.gain.value = Math.max(0, Number.isFinite(options.gain) ? options.gain : 1);
        adapter.source.connect(level);
        level.connect(output);
        const dispose = adapter.dispose.bind(adapter);
        adapter.dispose = () => { dispose(); level.disconnect(); };
      } else adapter.source.connect(output);
      return adapter;
    } catch (error) {
      adapter.dispose();
      throw error;
    }
  }

  /** Schedules a shared fade for all positional/world audio. */
  setWorldTransitionGain(targetGain: number, durationMs: number): void {
    const nextGain = Math.max(0, Math.min(1, Number.isFinite(targetGain) ? targetGain : 1));
    const gainParam = this.worldGainNode?.gain;
    const audioCtx = this.audioCtx;
    if (!gainParam || !audioCtx) {
      this.worldTransitionGain = nextGain;
      this.worldTransitionRamp = null;
      return;
    }

    const now = audioCtx.currentTime;
    const safeDurationMs = Number.isFinite(durationMs) ? Math.max(0, durationMs) : 0;
    // AudioParam.value can remain stale while the world bus has no active input.
    // Derive the ramp's current value from its scheduled audio-clock times.
    const ramp = this.worldTransitionRamp;
    const progress = ramp ? Math.max(0, Math.min(1, (now - ramp.start) / (ramp.end - ramp.start))) : 1;
    const currentGain = ramp ? ramp.from + (ramp.to - ramp.from) * progress : this.worldTransitionGain;
    this.worldTransitionGain = nextGain;
    this.worldTransitionRamp = safeDurationMs > 0
      ? { from: currentGain, to: nextGain, start: now, end: now + safeDurationMs / 1000 }
      : null;
    gainParam.cancelScheduledValues(now);
    gainParam.setValueAtTime(currentGain, now);
    if (safeDurationMs > 0) {
      gainParam.linearRampToValueAtTime(nextGain, now + safeDurationMs / 1000);
    } else {
      gainParam.setValueAtTime(nextGain, now);
    }
  }

  /** Routes all Web Audio output, retaining the selection until a context exists. */
  async setOutputDevice(deviceId: string): Promise<void> {
    this.outputDeviceId = deviceId;
    const context = this.audioCtx as (AudioContext & { setSinkId?: (id: string) => Promise<void> }) | null;
    if (typeof context?.setSinkId === 'function') {
      await context.setSinkId(deviceId);
    }
  }

  async configureOutboundStream(inputStream: MediaStream): Promise<MediaStream> {
    await this.ensureContext();
    if (!this.audioCtx) throw new DOMException('Microphone capture requires Web Audio.', 'NotSupportedError');

    if (this.outboundSource) {
      this.outboundSource.disconnect();
    }

    this.outboundSource = this.audioCtx.createMediaStreamSource(inputStream);
    if (!this.outboundInputGain) {
      this.outboundInputGain = this.audioCtx.createGain();
    }
    this.outboundInputGain.gain.value = this.outboundInputGainValue;
    if (!this.outboundDestination) {
      this.outboundDestination = this.audioCtx.createMediaStreamDestination();
    }

    this.outboundSource.connect(this.outboundInputGain);
    this.rebuildOutboundEffectGraph();

    return this.outboundDestination.stream;
  }

  /** Drop queued effects on mute and start with fresh effects on unmute. */
  setOutboundEnabled(enabled: boolean): void {
    if (this.outboundEnabled === enabled) return;
    this.outboundEnabled = enabled;
    this.rebuildOutboundEffectGraph();
  }

  getVoiceEffects(): EffectStage[] {
    return this.voiceEffects.map(stage => ({ ...stage }));
  }

  setVoiceEffects(stages: EffectStage[], selected = this.activeStage): void {
    this.activeStage = Math.max(0, Math.min(selected, stages.length - 1));
    if (JSON.stringify(this.voiceEffects) === JSON.stringify(stages)) return;
    this.voiceEffects = stages.map(stage => ({ ...stage }));
    this.rebuildOutboundEffectGraph();
  }

  getActiveVoiceEffectIndex(): number {
    return this.activeStage;
  }

  setOutputMode(mode: OutputMode): void {
    this.outputMode = mode;
    // Downmix after listener effects and UI playback. The published mic has its own destination.
    if (this.masterGainNode) {
      this.masterGainNode.channelCount = mode === 'mono' ? 1 : 2;
      this.masterGainNode.channelCountMode = mode === 'mono' ? 'explicit' : 'max';
    }
    this.refreshSpatialScene();
  }

  setSpatialMode(mode: SpatialMode): void {
    this.spatialMode = mode;
    this.refreshSpatialScene();
  }

  getSpatialMode(): SpatialMode {
    return this.spatialMode;
  }

  setListenerFacing(facingDeg: number): void {
    this.facingDeg = facingDeg;
    this.refreshSpatialScene();
  }

  private refreshSpatialScene(): void {
    if (this.audioCtx) configureSpatialAudio(this.audioCtx, this.spatialMode, this.outputMode, this.facingDeg);
  }

  registerSpatialUpdater(update: (listener: SpatialAudioPosition) => void): () => void {
    this.spatialUpdaters.add(update);
    return () => this.spatialUpdaters.delete(update);
  }

  resolveSpatialTransmission(source: SpatialAudioPosition, listener: SpatialAudioPosition): AcousticMix {
    return normalizeAcousticMix(this.spatialTransmissionResolver(source, listener));
  }

  /** Sets shared wall and acoustic-zone transmission for world audio. */
  setSpatialTransmissionResolver(resolver: SpatialTransmissionResolver): void {
    this.spatialTransmissionResolver = resolver;
  }

  setMasterVolume(value: number): number {
    const next = Math.max(0, Math.min(100, Number.isFinite(value) ? Math.round(value) : 50));
    this.masterVolume = next;
    if (this.masterGainNode && this.audioCtx) {
      this.masterGainNode.gain.setValueAtTime(next / 100, this.audioCtx.currentTime);
    }
    return this.masterVolume;
  }

  adjustMasterVolume(step: number): number {
    return this.setMasterVolume(this.masterVolume + step);
  }

  getMasterVolume(): number {
    return this.masterVolume;
  }

  toggleOutputMode(): OutputMode {
    this.setOutputMode(this.outputMode === 'stereo' ? 'mono' : 'stereo');
    return this.outputMode;
  }

  getOutputMode(): OutputMode {
    return this.outputMode;
  }

  setVoiceLayerEnabled(enabled: boolean): void {
    this.voiceLayerEnabled = enabled;
  }

  isVoiceLayerEnabled(): boolean {
    return this.voiceLayerEnabled;
  }

  setOutboundInputGain(value: number): number {
    const next = Math.max(0.01, Number.isFinite(value) ? value : 1);
    this.outboundInputGainValue = next;
    if (this.outboundInputGain && this.audioCtx) {
      this.outboundInputGain.gain.setValueAtTime(next, this.audioCtx.currentTime);
    }
    return next;
  }

  getOutboundInputGain(): number {
    return this.outboundInputGainValue;
  }

  toggleLoopback(): boolean {
    this.loopbackEnabled = !this.loopbackEnabled;
    this.rebuildOutboundEffectGraph();
    return this.loopbackEnabled;
  }

  /**
   * The voice this browser publishes, after voice effects and mute, and the
   * output it joins, so a talker hears themselves on a channel as others do.
   */
  localVoiceRoute(): { source: AudioNode; output: AudioNode } | null {
    const context = this.audioCtx;
    const published = this.outboundDestination?.stream;
    if (!context || !published || !this.voiceLayerEnabled) return null;
    if (this.localVoice?.stream !== published) {
      this.localVoice?.source.disconnect();
      this.localVoice = { stream: published, source: context.createMediaStreamSource(published) };
    }
    return { source: this.localVoice.source, output: this.worldGainNode ?? this.masterGainNode ?? context.destination };
  }

  /** Returns current loopback monitor state. */
  isLoopbackEnabled(): boolean {
    return this.loopbackEnabled;
  }

  /** Sets loopback monitor state directly. */
  setLoopbackEnabled(enabled: boolean): boolean {
    this.loopbackEnabled = enabled;
    this.rebuildOutboundEffectGraph();
    return this.loopbackEnabled;
  }

  async attachRemoteStream(
    peer: SpatialPeerRuntime,
    stream: MediaStream,
    canAttach: () => boolean = () => true,
  ): Promise<void> {
    this.cleanupPeerAudio(peer);
    let media: ReturnType<typeof createAudioElement> | undefined;
    let sourceNode: MediaStreamAudioSourceNode | undefined;
    let preferenceGain: GainNode | undefined;
    let renderer: SourceRenderer | undefined;
    let appended = false;
    let attached = false;
    const release = () => {
      if (this.peerAttachments.get(peer) !== release) return;
      this.peerAttachments.delete(peer);
      media?.dispose();
      if (appended) media?.element.remove();
      sourceNode?.disconnect();
      if (renderer) disconnectSourceRenderer(renderer);
      preferenceGain?.disconnect();
      peer.audioElement = peer.sourceNode = peer.preferenceGain = undefined;
      peer.gain = peer.occlusionFilter = peer.panner = undefined;
    };
    this.peerAttachments.set(peer, release);
    const isCurrent = () => this.peerAttachments.get(peer) === release && this.voiceLayerEnabled && canAttach();
    try {
      await this.ensureContext();
      const context = this.audioCtx;
      if (!context || !isCurrent()) return;
      media = createAudioElement(stream);
      await media.element.play().catch(() => undefined);
      if (!isCurrent()) return;
      document.body.appendChild(media.element);
      appended = true;
      sourceNode = context.createMediaStreamSource(stream);
      const identity = peer.id ? `voice:${peer.id}` : sourceRegistry(context).allocateId();
      preferenceGain = context.createGain();
      preferenceGain.gain.value = peer.voiceMuted ? 0 : peer.listenGain ?? 1;
      preferenceGain.connect(this.worldGainNode ?? this.masterGainNode ?? context.destination);
      renderer = createSourceRenderer(context, preferenceGain, undefined, { id: identity, ownerId: peer.id ?? identity, timelineId: identity, acousticAnchorId: peer.id ? voiceAudioId(peer.id) : undefined, layer: 'voice' });
      sourceNode.connect(sourceRendererInput(renderer.gain));
      ownSourceRenderer(renderer, release);
      peer.audioElement = media.element;
      peer.sourceNode = sourceNode;
      peer.preferenceGain = preferenceGain;
      peer.gain = renderer.gain;
      peer.occlusionFilter = renderer.occlusionFilter;
      peer.panner = renderer.panner;
      attached = true;
      this.requestSpatialUpdate?.();
    } catch (error) {
      audioDiagnostics.report({ sourceId: peer.id ?? peer.nickname, kind: 'playback', detail: String(error) });
    } finally {
      if (!attached) release();
    }
  }

  updateSpatialAudio(peers: Iterable<SpatialPeerRuntime>, playerPosition: { x: number; y: number; z: number }): void {
    if (!this.audioCtx) return;

    for (const peer of peers) {
      if (!peer.gain) continue;
      const acousticGain = Number.isFinite(peer.acousticGain)
        ? Math.max(0, Math.min(1, peer.acousticGain as number))
        : 1;
      const source = peer.voicePosition ?? peer;
      const mix = acousticGain > 0 ? resolveSpatialMix({
        dx: source.x - playerPosition.x,
        dy: source.y - playerPosition.y,
        dz: source.z - playerPosition.z,
        range: hearingRadius,
        nearFieldDistance: VOICE_PRESENTATION.nearFieldDistance,
        nearFieldGain: VOICE_PRESENTATION.nearFieldGain,
      }) : null;
      const listenGain = Number.isFinite(peer.listenGain) ? Math.max(0, peer.listenGain as number) : 1;
      if (peer.preferenceGain) peer.preferenceGain.gain.setTargetAtTime(peer.voiceMuted ? 0 : listenGain, this.audioCtx.currentTime, 0.02);
      const scaledMix = mix ? { ...mix, gain: peer.preferenceGain ? mix.gain : peer.voiceMuted ? 0 : mix.gain * listenGain } : null;
      if (peer.occlusionFilter && peer.panner) renderSource({ gain: peer.gain, occlusionFilter: peer.occlusionFilter, panner: peer.panner }, this.audioCtx, scaledMix,
        { gain: acousticGain, lowpassHz: peer.occlusionLowpassHz ?? 20_000 });
      else applySpatialMixToNodes({ audioCtx: this.audioCtx, gainNode: peer.gain, pannerNode: peer.panner ?? null, mix: scaledMix ? { ...scaledMix, gain: scaledMix.gain * acousticGain } : null, transition: 'target' });
    }
  }

  /** Updates sampled and synthesized world audio against the current listener. */
  updateSpatialSamples(playerPosition: SpatialAudioPosition): void {
    if (!this.audioCtx) return;
    sourceRegistry(this.audioCtx).listeners.set('local', playerPosition);
    for (const update of this.spatialUpdaters) update(playerPosition);
    for (const sample of Array.from(this.activeSpatialSamples)) {
      this.applySpatialSampleRuntime(sample, playerPosition);
    }
  }

  sfxLocate(peer: { x: number; y: number; z: number }): void {
    const spatialMix = resolveSpatialMix({ dx: peer.x, dy: peer.y, dz: peer.z, range: hearingRadius, baseGain: 0.5 });
    if (spatialMix) this.playSound({ freq: 880, duration: 0.2, type: 'sine', spatialMix });
  }

  sfxUiConfirm(): void {
    this.playSound({ freq: 880, duration: 0.1, gain: 0.5 });
  }

  sfxUiCancel(): void {
    this.playSound({ freq: 440, duration: 0.1, type: 'sawtooth', gain: 0.3 });
  }

  sfxUiBlip(frequency = 660): void {
    this.playSound({ freq: frequency, duration: 0.05, type: 'triangle', gain: 0.35 });
  }

  sfxEffectLevel(isDefault: boolean): void {
    this.playSound({ freq: isDefault ? 659.25 : 440, duration: 0.1, type: 'sine', gain: 0.35 });
  }

  sfxTileDiscoveryPing(hasItem: boolean, directions: { dx: number; dy: number; dz: number }[]): void {
    const duration = 0.12;
    if (hasItem) this.playSound({ freq: 1320, duration, type: 'sine', gain: 0.45 });
    directions.forEach(({ dx, dy, dz }, index) => {
      const horizontal = Math.hypot(dx, dy);
      const spatialMix = { dx, dy, dz, distance: Math.hypot(horizontal, dz), pan: horizontal ? dx / horizontal : 0, gain: 0.45 };
      this.playSound({ freq: 1760, duration, type: 'sine', spatialMix, delay: (Number(hasItem) + index) * duration });
    });
  }

  sfxTileUserPing(): void {
    this.playSound({ freq: 880, duration: 0.12, type: 'sine', gain: 0.45 });
  }

  /** Loop one world sample while allowing its source to follow a moving peer. */
  async startLoopingSpatialSample(
    url: string,
    sourcePosition: SpatialSamplePosition,
    playerPosition: SpatialAudioPosition,
    gain = 1,
    range = hearingRadius,
  ): Promise<SpatialSampleLoop | null> {
    return this.startSpatialSample(url, sourcePosition, () => playerPosition, gain, range, true);
  }

  private async startSpatialSample(
    url: string,
    sourcePosition: SpatialSamplePosition,
    getListener: () => SpatialAudioPosition,
    gain: number,
    range: number,
    loop: boolean,
    signal?: AbortSignal,
  ): Promise<SpatialSamplePlayback | null> {
    const beforeDecode = this.audioCtx ? sourceRegistry(this.audioCtx).listeners.get('local') : undefined;
    await this.ensureContext();
    const { audioCtx, sfxGainNode } = this;
    if (!audioCtx || !sfxGainNode || signal?.aborted) return null;

    try {
      const registry = sourceRegistry(audioCtx);
      const buffer = await this.getSampleBuffer(url);
      if (signal?.aborted) return null;
      const instanceId = registry.allocateId();
      const renderer = createSourceRenderer(audioCtx, this.worldGainNode ?? sfxGainNode, sourcePosition.itemId ? 'item' : undefined, { id: instanceId, ownerId: sourcePosition.itemId ?? 'world', assetId: url, timelineId: instanceId, acousticAnchorId: sourcePosition.acousticAnchorId, environmentSelection: sourcePosition.environmentSelection, isolateEffects: true, layer: 'world' });
      const runtime: ActiveSpatialSampleRuntime = {
        position: sourcePosition,
        range: Math.max(1, range),
        baseGain: gain,
        renderer,
      };
      const playback = startBufferPlayback(audioCtx, buffer, sourceRendererInput(renderer.gain), {
        loop, signal, tailSeconds: () => sourceRendererTailSeconds(renderer),
        prepare: () => {
          this.applySpatialSampleRuntime(runtime, getListener(), loop ? SAMPLE_FADE_SECONDS : 'one-shot');
          this.activeSpatialSamples.add(runtime);
          if (registry.listeners.get('local') !== beforeDecode) this.requestSpatialUpdate?.();
        },
        release: () => {
          this.activeSpatialSamples.delete(runtime);
          disconnectSourceRenderer(renderer);
        },
      });
      if (!playback) return null;
      ownSourceRenderer(renderer, playback.stop);
      return {
        ...playback,
        updateSource: position => { runtime.position = position; },
      };
    } catch (error) {
      audioDiagnostics.report({ sourceId: sourcePosition.itemId ?? url, resource: url, kind: 'playback', detail: String(error) });
      return null;
    }
  }

  /** Resolve at playback completion or cancellation; silent gain still owns its timeline. */
  async playOwnedSpatialSample(url: string, source: SpatialSamplePosition, listener: SpatialAudioPosition,
    gain: number, range: number, signal: AbortSignal): Promise<boolean> {
    const playback = await this.startOwnedSpatialSample(url, source, () => listener, gain, range, signal);
    if (playback) await playback.finished;
    return playback !== null;
  }

  /** Start a sequence member with separate input-end and effect-retirement clocks. */
  async startOwnedSpatialSample(url: string, source: SpatialSamplePosition, getListener: () => SpatialAudioPosition,
    gain: number, range: number, signal: AbortSignal): Promise<SpatialSamplePlayback | null> {
    return this.startSpatialSample(url, source, getListener, gain, range, false, signal);
  }

  /** Plays one spatial sample and resolves when playback finishes. */
  async playSample(url: string, gain = 1, fadeInMs = 0, waitForEnd = false): Promise<void> {
    await this.ensureContext();
    const { audioCtx, sfxGainNode } = this;
    if (!audioCtx || !sfxGainNode) return;
    if (gain <= 0) return;

    try {
      const buffer = await this.getSampleBuffer(url);
      const gainNode = audioCtx.createGain();
      const safeFadeMs = Number.isFinite(fadeInMs) ? Math.max(0, fadeInMs) : 0;
      const playback = startBufferPlayback(audioCtx, buffer, gainNode, {
        prepare: () => {
          gainNode.gain.setValueAtTime(0, audioCtx.currentTime);
          if (safeFadeMs > 0) gainNode.gain.linearRampToValueAtTime(gain, audioCtx.currentTime + safeFadeMs / 1000);
          else gainNode.gain.setTargetAtTime(gain, audioCtx.currentTime, SAMPLE_FADE_SECONDS);
          gainNode.connect(sfxGainNode);
        },
        release: () => gainNode.disconnect(),
      });
      if (waitForEnd) await playback?.finished;
    } catch (error) {
      audioDiagnostics.report({ sourceId: 'ui', resource: url, kind: 'playback', detail: String(error) });
    }
  }

  /** Decode a bounded set of short samples after user-initiated audio setup. */
  async preloadSamples(urls: readonly string[]): Promise<void> {
    if (!this.audioCtx || this.audioCtx.state === 'closed') return;
    const samples = Array.from(new Set(urls)).slice(0, 64);
    for (let offset = 0; offset < samples.length; offset += 4) {
      await Promise.allSettled(samples.slice(offset, offset + 4).map(url => this.getSampleBuffer(url)));
    }
  }

  /** Starts a looping sample and returns a stop callback for explicit teardown. */
  async startLoopingSample(url: string, gain = 1, { localFeedback = false }: { localFeedback?: boolean } = {}): Promise<(() => void) | null> {
    return this.startCenteredSample(url, gain, true, {
      ownerId: 'local-world', layer: localFeedback ? 'local-feedback' : 'world', environmentMode: 'listener',
    });
  }

  /** Cancel local world cues, including decode work admitted by the previous session. */
  cleanupLocalWorldAudio(): void {
    this.localPlaybackGeneration++;
    if (this.audioCtx) {
      sourceRegistry(this.audioCtx).releaseOwner('local-world');
      sourceRegistry(this.audioCtx).releaseOwner('world-sample');
    }
  }

  /** Cancel layer-controlled one-shots without interrupting protected local feedback. */
  cleanupLocalWorldSamples(): void {
    this.worldSampleGeneration++;
    if (this.audioCtx) sourceRegistry(this.audioCtx).releaseOwner('world-sample');
  }

  /** Actor-local world feedback shares environment routing while UI cues remain lightweight. */
  async playLocalWorldSample(url: string, gain: number, selection: EnvironmentSelection, localFeedback = false): Promise<void> {
    await this.startCenteredSample(url, gain, false, {
      ownerId: localFeedback ? 'local-world' : 'world-sample', layer: localFeedback ? 'local-feedback' : 'world', environmentSelection: selection,
    });
  }

  private async startCenteredSample(url: string, gain: number, loop: boolean,
    identity: Omit<SourceIdentity, 'id'>): Promise<(() => void) | null> {
    const generation = this.localPlaybackGeneration;
    const worldGeneration = this.worldSampleGeneration;
    await this.ensureContext();
    const { audioCtx, sfxGainNode } = this;
    if (!audioCtx || !sfxGainNode || gain <= 0) return null;
    try {
      const buffer = await this.getSampleBuffer(url);
      if (generation !== this.localPlaybackGeneration
        || (identity.ownerId === 'world-sample' && worldGeneration !== this.worldSampleGeneration)) return null;
      const instanceId = sourceRegistry(audioCtx).allocateId();
      const renderer = createSourceRenderer(audioCtx, sfxGainNode, undefined, { ...identity, id: instanceId, assetId: url, timelineId: instanceId, isolateEffects: true });
      const center = resolveSpatialMix({ dx: 0, dy: 0, range: hearingRadius, baseGain: gain });
      const open = { gain: 1, lowpassHz: 20_000 };
      const update = () => renderSource(renderer, audioCtx, center, open);
      let unregister = () => {};
      const playback = startBufferPlayback(audioCtx, buffer, sourceRendererInput(renderer.gain), {
        loop, tailSeconds: () => sourceRendererTailSeconds(renderer),
        prepare: () => {
          renderSource(renderer, audioCtx, center, open, loop ? undefined : 'one-shot');
          unregister = this.registerSpatialUpdater(update);
        },
        release: () => {
          unregister();
          disconnectSourceRenderer(renderer);
        },
      });
      if (!playback) return null;
      ownSourceRenderer(renderer, playback.stop);
      return playback.stop;
    } catch (error) {
      audioDiagnostics.report({ sourceId: identity.ownerId, resource: url, kind: 'playback', detail: String(error) });
      return null;
    }
  }

  cleanupPeerAudio(peer: SpatialPeerRuntime): void {
    this.peerAttachments.get(peer)?.();
  }

  private rebuildOutboundEffectGraph(): void {
    if (!this.audioCtx || !this.outboundInputGain || !this.outboundDestination) {
      return;
    }

    disconnectEffectRuntime(this.outboundEffectRuntime);
    this.outboundEffectRuntime = null;
    disconnectEffectRuntime(this.loopbackRuntime);
    this.loopbackRuntime = null;
    this.outboundInputGain.disconnect();
    if (!this.outboundEnabled) return;

    this.outboundEffectRuntime = connectEffectStages(
      this.audioCtx,
      this.outboundInputGain,
      this.outboundDestination,
      this.voiceEffects,
    );
    if (!this.loopbackEnabled) {
      return;
    }
    this.loopbackRuntime = connectEffectStages(
      this.audioCtx,
      this.outboundInputGain,
      this.masterGainNode ?? this.audioCtx.destination,
      this.voiceEffects,
    );
  }

  private playSound(spec: SoundSpec): void {
    const { audioCtx, sfxGainNode } = this;
    if (!audioCtx || !sfxGainNode) return;

    const finalGain = spec.spatialMix?.gain ?? spec.gain ?? 1;

    if (finalGain <= 0) return;

    let oscillator: OscillatorNode | undefined;
    let gainNode: GainNode | undefined;
    let renderer: SourceRenderer | undefined;
    let finished = false;
    const finish = () => {
      if (finished) return;
      finished = true;
      oscillator?.disconnect(); gainNode?.disconnect();
      if (renderer) disconnectSourceRenderer(renderer);
    };
    const startTime = audioCtx.currentTime + (spec.delay ?? 0);
    const endTime = startTime + spec.duration;
    try {
      oscillator = audioCtx.createOscillator();
      oscillator.type = spec.type ?? 'sine';
      oscillator.frequency.setValueAtTime(spec.freq, startTime);
      gainNode = audioCtx.createGain();
      gainNode.gain.setValueAtTime(finalGain, startTime);
      gainNode.gain.exponentialRampToValueAtTime(0.001, endTime);
      oscillator.connect(gainNode);
      if (spec.spatialMix) {
        renderer = createSourceRenderer(audioCtx, this.worldGainNode ?? sfxGainNode, undefined, {
          id: sourceRegistry(audioCtx).allocateId(), ownerId: 'local-world', layer: 'local-feedback', environmentMode: 'navigation',
        });
        renderer.gain.gain.value = 1;
        renderSource(renderer, audioCtx, { ...spec.spatialMix, gain: 1 }, { gain: 1, lowpassHz: 20_000 });
        updateSpatialPanner(renderer.panner, spec.spatialMix, true);
        gainNode.connect(sourceRendererInput(renderer.gain));
        ownSourceRenderer(renderer, () => { try { oscillator?.stop(); } finally { finish(); } });
      } else gainNode.connect(sfxGainNode);

      oscillator.onended = finish;
      oscillator.start(startTime);
      // End the input on cue. Keep the route alive on the audio clock for echo and reverb.
      const tail = renderer ? sourceRendererTailSeconds(renderer) : 0;
      if (tail) gainNode.gain.setValueAtTime(0, endTime);
      oscillator.stop(endTime + tail);
    } catch (error) {
      finish();
      audioDiagnostics.report({ sourceId: spec.spatialMix ? 'local-world' : 'ui', kind: 'playback', detail: String(error) });
    }
  }

  private applySpatialSampleRuntime(
    sample: ActiveSpatialSampleRuntime,
    playerPosition: SpatialAudioPosition,
    attack?: number | 'one-shot',
  ): void {
    if (!this.audioCtx) return;
    const { position, renderer } = sample;
    const acoustic = this.resolveSpatialTransmission(position, playerPosition);
    const baseMix = resolveSpatialMix({
      dx: position.x - playerPosition.x, dy: position.y - playerPosition.y,
      dz: position.z - playerPosition.z, range: sample.range, baseGain: sample.baseGain,
    });
    renderSource(renderer, this.audioCtx, baseMix, acoustic, attack, position);
  }

  private async getSampleBuffer(url: string): Promise<AudioBuffer> {
    if (!this.audioCtx) throw new Error('Audio context not initialized');
    return this.decodedAssets.get(this.audioCtx, url);
  }
}
