import type { ChannelRoutes as ChannelRoutesMessage, ChannelSound } from '../network/domains/audio';
import type { WorldItem } from '../state/gameState';
import type { AcousticMix } from './acoustics';
import type { SpatialPeerRuntime } from './audioEngine';
import { resolveEffectChain, setEffectDistance, type EffectStage } from './effects';
import { emitterTimelinePosition, playbackSourceKey, resolveTransmittedSound, seekToPlaylistPlayhead } from './itemSoundSource';
import { createMediaAdapter, type MediaAdapter } from './mediaAdapter';
import { acquireStreamMedia } from './streamMedia';
import { disconnectSourceEffects, updateSourceEffects, type SourceEffects } from './sourceEffects';
import { createSourceRenderer, disconnectSourceRenderer, renderSource, type SourceRenderer } from './sourceRenderer';
import { resolveSpatialMix, type SpatialMixResult } from './spatial';
import { volumePercentToGain } from './volume';
import { playbackRange, resolveWorldItemSourcePosition } from './worldItemPosition';

type Listener = { x: number; y: number; z: number };
type SpeakerConfig = { range: number; directional: boolean; facingDeg: number };
type Output = ChannelRoutesMessage['outputs'][number];
type Input = ChannelRoutesMessage['inputs'][number];
/** Where an input's audio comes from and the gain it joins on the way out. */
export type ChannelInputSource = { source: AudioNode; output: AudioNode };

export type ChannelRouteDependencies = {
  item: (id: string) => WorldItem | undefined;
  /** The receiving item's emitted-sound range and direction, as its emitter uses. */
  spatialConfig: (item: WorldItem) => SpeakerConfig;
  /** The grid's wall and cabin plan for a receiver's source. */
  acousticMix: (sourceId: string) => AcousticMix;
  /** Where transmitted media joins the mix: the Items layer output. */
  mediaOutput: () => AudioNode | null;
  /** A transmitter's playable URL, as its own emitter would resolve it. */
  mediaUrl: (url: string) => string;
};

/** This browser's own talker id and published voice, for hearing yourself on a channel. */
export type ChannelSelf = { id: string; voice: () => ChannelInputSource | null };

type Route = SourceEffects & { input: Input; output: Output; source: ChannelInputSource; renderer: SourceRenderer };
type SharedMedia = { adapter: MediaAdapter; key: string; started: boolean };

const RECEIVER_SOURCE = /^item:(.+):emit$/;
const CENTERED: Omit<SpatialMixResult, 'gain'> = { dx: 0, dy: 0, dz: 0, distance: 0, pan: 0 };
const NO_EFFECTS: readonly EffectStage[] = [];

/** Whether an output plays an input: same channel, and the input's own region output if scoped. */
function reaches(output: Pick<Output, 'channelId' | 'inputId'>, channelId: string, inputId: string): boolean {
  return output.channelId === channelId && (output.inputId == null || output.inputId === inputId);
}

/**
 * Plays what the grid routes through audio channels: each talker or
 * transmitter on a channel from every output this listener hears it from.
 * A receiving item plays it as its own emitted sound would, through its
 * effects; a region output plays it evenly around the listener. Talkers share
 * their received stream, volume and mute; your own voice comes from your
 * published voice. A transmitter's media is one element per selection, shared
 * by every output and kept on the grid's clock.
 */
export class ChannelRoutes {
  private routes: ChannelRoutesMessage = { type: 'channel_routes', outputs: [], inputs: [] };
  private readonly active = new Map<string, Route>();
  private readonly media = new Map<string, SharedMedia>();
  private readonly localGains = new Map<string, number>();

  constructor(private readonly deps: ChannelRouteDependencies) {}

  /** Replace what the grid says this listener hears through channels. */
  setRoutes(routes: ChannelRoutesMessage): void {
    this.routes = routes;
    this.localGains.clear();
    for (const output of routes.outputs) {
      if (output.sourceId) this.localGains.set(output.sourceId,
        Math.min(this.localGains.get(output.sourceId) ?? 1, output.localGain ?? 1));
    }
  }

  /** The grid's interruption of independently assigned audio at this receiver. */
  localGain(sourceId: string): number { return this.localGains.get(sourceId) ?? 1; }

  /** Talkers heard only through channels still need their stream subscribed. */
  talkers(): Set<string> {
    return new Set(this.routes.inputs.flatMap(input => input.kind === 'voice' && input.talkerId ? [input.talkerId] : []));
  }

  /** How many input and output pairs are playing, for tests and diagnostics. */
  get size(): number { return this.active.size; }

  /** Match renderers to the current routes and place each one for this frame. */
  update(context: AudioContext | null, peers: Iterable<SpatialPeerRuntime>, listener: Listener, self?: ChannelSelf): void {
    if (!context) { this.releaseAudio(); return; }
    const voices = new Map<string, ChannelInputSource>();
    for (const peer of peers) {
      if (peer.id && peer.sourceNode && peer.preferenceGain) voices.set(peer.id, { source: peer.sourceNode, output: peer.preferenceGain });
    }
    // Tap the published voice only when the grid routes this talker to themselves.
    const routedSelf = self && this.routes.inputs.some(input => input.kind === 'voice' && input.talkerId === self.id);
    const own = routedSelf ? self.voice() : null;
    if (self && own) voices.set(self.id, own);
    const wantedMedia = new Set<string>();
    const wanted = new Set<string>();
    for (const input of this.routes.inputs) {
      const source = input.kind === 'voice'
        ? voices.get(input.talkerId ?? '')
        : this.mediaSource(context, input, wantedMedia);
      if (!source) continue;
      for (const output of this.routes.outputs) {
        if (!reaches(output, input.channelId, input.id)) continue;
        const key = `${input.id}|${input.talkerId ?? ''}|${output.channelId}|${output.sourceId ?? 'region'}|${output.inputId ?? ''}`;
        wanted.add(key);
        let current = this.active.get(key);
        if (current && (current.source.source !== source.source || current.source.output !== source.output)) { this.release(key); current = undefined; }
        if (!current) {
          current = this.create(context, key, input, output, source);
          this.active.set(key, current);
        }
        current.input = input;
        current.output = output;
        this.render(context, current, listener);
      }
    }
    for (const key of [...this.active.keys()]) if (!wanted.has(key)) this.release(key);
    for (const [key, shared] of [...this.media]) {
      if (!wantedMedia.has(key)) { shared.adapter.dispose(); this.media.delete(key); }
    }
  }

  /**
   * Play a rule's one-shot from every output that hears it. `play` places it
   * at a receiver (with its range) or, with no position, evenly around you.
   */
  playSound(sound: ChannelSound, play: (url: string, placement: { item: WorldItem; sourceId: string; range: number } | null, gain: number) => void): void {
    for (const output of this.routes.outputs) {
      if (!reaches(output, sound.channelId, sound.inputId)) continue;
      const gain = (sound.gain ?? 1) * output.gain;
      if (!output.sourceId) { play(sound.sound, null, gain); continue; }
      const receiver = this.receiver(output.sourceId);
      if (!receiver) continue;
      const config = this.deps.spatialConfig(receiver);
      play(sound.sound, { item: receiver, sourceId: output.sourceId, range: playbackRange(config.range) },
        gain * volumePercentToGain(receiver.params.emitVolume, 100));
    }
  }

  clear(): void {
    this.setRoutes({ type: 'channel_routes', outputs: [], inputs: [] });
    this.releaseAudio();
  }

  private releaseAudio(): void {
    for (const key of [...this.active.keys()]) this.release(key);
    for (const shared of this.media.values()) shared.adapter.dispose();
    this.media.clear();
  }

  private receiver(sourceId: string): WorldItem | undefined {
    const itemId = RECEIVER_SOURCE.exec(sourceId)?.[1];
    return itemId ? this.deps.item(itemId) : undefined;
  }

  /** The transmitter's shared media element, started on the grid's clock. */
  private mediaSource(context: AudioContext, input: Input, wanted: Set<string>): ChannelInputSource | undefined {
    const transmitter = input.itemId ? this.deps.item(input.itemId) : undefined;
    const output = this.deps.mediaOutput();
    const url = transmitter ? resolveTransmittedSound(transmitter) : '';
    if (!transmitter || !output || !url) return undefined;
    const key = playbackSourceKey(transmitter, url);
    wanted.add(key);
    let shared = this.media.get(key);
    if (!shared) {
      const playback = transmitter.soundPlayback;
      const streaming = (playback?.entryKind ?? playback?.kind) === 'stream';
      const resolved = this.deps.mediaUrl(url);
      try {
        const adapter = streaming ? acquireStreamMedia(context, resolved) : createMediaAdapter(context, resolved, {
          loop: !playback?.sequence && !streaming, preload: 'metadata',
        });
        seekToPlaylistPlayhead(adapter.element, transmitter);
        shared = { adapter, key, started: false };
        this.media.set(key, shared);
        this.syncToGrid(shared, transmitter);
      } catch {
        return undefined;
      }
    }
    if (!shared.started) {
      shared.started = true;
      void shared.adapter.play().catch(() => { if (shared) shared.started = false; });
    }
    return { source: shared.adapter.source, output };
  }

  /** Keep a finite recording where the grid's playhead says, as every listener hears it. */
  private syncToGrid(shared: SharedMedia, transmitter: WorldItem): void {
    const playback = transmitter.soundPlayback;
    if (playback?.kind !== 'recording' || playback.sequence == null) return;
    const element = shared.adapter.element;
    const receivedAt = transmitter.soundPlaybackReceivedAt ?? performance.now();
    const seek = () => {
      const position = emitterTimelinePosition(playback.elapsedMs, Math.max(0, performance.now() - receivedAt), 0, element.duration, 1, 0);
      if (position?.kind === 'play' && Math.abs(element.currentTime - position.mediaSeconds) >= 0.2) {
        try { element.currentTime = Math.min(position.mediaSeconds, Math.max(0, element.duration - 0.01)); } catch { /* Not seekable yet. */ }
      }
    };
    element.addEventListener('loadedmetadata', seek, { once: true });
  }

  private create(context: AudioContext, key: string, input: Input, output: Output, source: ChannelInputSource): Route {
    const ownerId = input.kind === 'voice' ? input.talkerId ?? input.id : input.itemId ?? input.id;
    const renderer = createSourceRenderer(context, source.output, undefined, {
      id: `channel:${key}`, ownerId, timelineId: `channel:${key}`, layer: input.kind === 'voice' ? 'voice' : 'item',
      // A receiver sounds where it stands; a region output sounds in the listener's region.
      ...(output.sourceId ? { acousticAnchorId: output.sourceId } : { environmentMode: 'listener' as const }),
    });
    const effectInput = context.createGain();
    source.source.connect(effectInput);
    // Starts with no effects; the first render installs the receiver's chain.
    const route: Route = { input, output, source, renderer, gain: renderer.gain, effectInput, effectRuntime: null, effectKey: '' };
    updateSourceEffects(route, context, NO_EFFECTS);
    return route;
  }

  private render(context: AudioContext, current: Route, listener: Listener): void {
    const { input, output, renderer } = current;
    const transmitter = input.kind === 'media' && input.itemId ? this.deps.item(input.itemId) : undefined;
    // A transmitter's own library and playlist volume applies wherever it plays.
    const level = input.gain * output.gain * (transmitter?.soundPlayback?.gain ?? 1);
    if (!output.sourceId) {
      updateSourceEffects(current, context, NO_EFFECTS);
      renderSource(renderer, context, { ...CENTERED, gain: level }, { gain: 1, lowpassHz: 20_000 });
      return;
    }
    const receiver = this.receiver(output.sourceId);
    if (!receiver || receiver.params.enabled === false) {
      renderSource(renderer, context, null, { gain: 1, lowpassHz: 20_000 });
      return;
    }
    // The receiver's own emitted-sound effects, as its emitter applies them.
    updateSourceEffects(current, context, resolveEffectChain(receiver.params.emitEffects, receiver.params.emitEffect, receiver.params.emitEffectValue));
    const config = this.deps.spatialConfig(receiver);
    const position = resolveWorldItemSourcePosition(receiver, listener.z, listener.x, listener.y);
    const dx = position.x - listener.x, dy = position.y - listener.y, dz = position.z - listener.z;
    setEffectDistance(current.effectRuntime, Math.hypot(dx, dy, dz));
    const mix = resolveSpatialMix({
      dx, dy, dz,
      range: playbackRange(config.range), nearFieldDistance: 1, nearFieldGain: 1, nearFieldCenterPan: true,
      directional: { enabled: config.directional, facingDeg: config.facingDeg, coneDeg: 120, rearGain: 0.4 },
    });
    const volume = volumePercentToGain(receiver.params.emitVolume, 100);
    renderSource(renderer, context, mix ? { ...mix, gain: mix.gain * volume * level } : null,
      this.deps.acousticMix(output.sourceId), undefined, position);
  }

  private release(key: string): void {
    const current = this.active.get(key);
    if (!current) return;
    this.active.delete(key);
    try { current.source.source.disconnect(current.effectInput); } catch { /* already disconnected with its stream */ }
    disconnectSourceEffects(current);
    disconnectSourceRenderer(current.renderer);
  }
}
