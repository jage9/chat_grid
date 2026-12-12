import type { VoicePaRoute } from '../network/domains/audio';
import type { WorldItem } from '../state/gameState';
import type { AcousticMix } from './acoustics';
import type { SpatialPeerRuntime } from './audioEngine';
import { resolveEffectChain, setEffectDistance, type EffectStage } from './effects';
import { disconnectSourceEffects, updateSourceEffects, type SourceEffects } from './sourceEffects';
import { createSourceRenderer, disconnectSourceRenderer, renderSource, type SourceRenderer } from './sourceRenderer';
import { resolveSpatialMix, type SpatialMixResult } from './spatial';
import { volumePercentToGain } from './volume';
import { playbackRange, resolveWorldItemSourcePosition } from './worldItemPosition';

type Listener = { x: number; y: number; z: number };
type SpeakerConfig = { range: number; directional: boolean; facingDeg: number };
/** Where a route's voice comes from and the gain it joins on the way out. */
export type PaVoiceInput = { source: AudioNode; output: AudioNode };

export type PaVoiceDependencies = {
  item: (id: string) => WorldItem | undefined;
  /** The speaker item's emitted-sound range and direction, as its emitter uses. */
  spatialConfig: (item: WorldItem) => SpeakerConfig;
  /** The grid's wall and cabin plan for the speaker's source. */
  acousticMix: (sourceId: string) => AcousticMix;
};

/** This browser's own talker id and published voice, for hearing yourself on the PA. */
export type PaSelf = { id: string; voice: () => PaVoiceInput | null };

type Route = SourceEffects & { route: VoicePaRoute; input: PaVoiceInput; renderer: SourceRenderer };

const SPEAKER_SOURCE = /^item:(.+):emit$/;
const CENTERED: Omit<SpatialMixResult, 'gain'> = { dx: 0, dy: 0, dz: 0, distance: 0, pan: 0 };
const NO_EFFECTS: readonly EffectStage[] = [];

/**
 * Plays talkers a second time where the grid's PA routes say: from a speaker
 * item, as its emitted sound would play, through that item's effects, or
 * evenly around the listener for a region, in the region's environment.
 * Other talkers share their received stream and personal volume and mute; a
 * talker's own routes play their published voice, after voice effects.
 */
export class PaVoiceRoutes {
  private readonly active = new Map<string, Route>();

  constructor(private readonly deps: PaVoiceDependencies) {}

  /** Match renderers to the current routes and place each one for this frame. */
  update(context: AudioContext | null, peers: Iterable<SpatialPeerRuntime>, routes: readonly VoicePaRoute[], listener: Listener, self?: PaSelf): void {
    if (!context) { this.clear(); return; }
    const inputs = new Map<string, PaVoiceInput>();
    for (const peer of peers) {
      if (peer.id && peer.sourceNode && peer.preferenceGain) inputs.set(peer.id, { source: peer.sourceNode, output: peer.preferenceGain });
    }
    // Tap the published voice only when the grid routes this talker to themselves.
    const own = self && routes.some(route => route.talkerId === self.id) ? self.voice() : null;
    if (self && own) inputs.set(self.id, own);
    const wanted = new Set<string>();
    for (const route of routes) {
      const input = inputs.get(route.talkerId);
      if (!input) continue;
      const key = `${route.talkerId}|${route.sourceId ?? 'region'}`;
      wanted.add(key);
      let current = this.active.get(key);
      if (current && (current.input.source !== input.source || current.input.output !== input.output)) { this.release(key); current = undefined; }
      if (!current) {
        current = this.create(context, key, route, input);
        this.active.set(key, current);
      }
      current.route = route;
      this.render(context, current, listener);
    }
    for (const key of [...this.active.keys()]) if (!wanted.has(key)) this.release(key);
  }

  /** How many routes are playing, for tests and diagnostics. */
  get size(): number { return this.active.size; }

  clear(): void {
    for (const key of [...this.active.keys()]) this.release(key);
  }

  private create(context: AudioContext, key: string, route: VoicePaRoute, input: PaVoiceInput): Route {
    const renderer = createSourceRenderer(context, input.output, undefined, {
      id: `pa:${key}`, ownerId: route.talkerId, timelineId: `pa:${key}`, layer: 'voice',
      // A speaker sounds where it stands; a region PA sounds in the listener's region.
      ...(route.sourceId ? { acousticAnchorId: route.sourceId } : { environmentMode: 'listener' as const }),
    });
    const effectInput = context.createGain();
    input.source.connect(effectInput);
    // Starts with no effects; the first render installs the speaker's chain.
    const routeState: Route = { route, input, renderer, gain: renderer.gain, effectInput, effectRuntime: null, effectKey: '' };
    updateSourceEffects(routeState, context, NO_EFFECTS);
    return routeState;
  }

  private render(context: AudioContext, current: Route, listener: Listener): void {
    const { route, renderer } = current;
    if (!route.sourceId) {
      updateSourceEffects(current, context, NO_EFFECTS);
      renderSource(renderer, context, { ...CENTERED, gain: route.gain }, { gain: 1, lowpassHz: 20_000 });
      return;
    }
    const itemId = SPEAKER_SOURCE.exec(route.sourceId)?.[1];
    const speaker = itemId ? this.deps.item(itemId) : undefined;
    // A speaker may also be playing its channel's transmitted stream; the channel id marks it either way.
    if (!speaker?.soundPlayback?.channelId) {
      renderSource(renderer, context, null, { gain: 1, lowpassHz: 20_000 });
      return;
    }
    // The speaker's own emitted-sound effects, as its emitter applies them.
    updateSourceEffects(current, context, resolveEffectChain(speaker.params.emitEffects, speaker.params.emitEffect, speaker.params.emitEffectValue));
    const config = this.deps.spatialConfig(speaker);
    const position = resolveWorldItemSourcePosition(speaker, listener.z, listener.x, listener.y);
    const dx = position.x - listener.x, dy = position.y - listener.y, dz = position.z - listener.z;
    setEffectDistance(current.effectRuntime, Math.hypot(dx, dy, dz));
    const mix = resolveSpatialMix({
      dx, dy, dz,
      range: playbackRange(config.range), nearFieldDistance: 1, nearFieldGain: 1, nearFieldCenterPan: true,
      directional: { enabled: config.directional, facingDeg: config.facingDeg, coneDeg: 120, rearGain: 0.4 },
    });
    // The speaker's own volume; the grid's route gain already carries the channel's volume.
    const volume = volumePercentToGain(speaker.params.emitVolume, 100);
    renderSource(renderer, context, mix ? { ...mix, gain: mix.gain * volume * route.gain } : null,
      this.deps.acousticMix(route.sourceId), undefined, position);
  }

  private release(key: string): void {
    const current = this.active.get(key);
    if (!current) return;
    this.active.delete(key);
    try { current.input.source.disconnect(current.effectInput); } catch { /* already disconnected with its stream */ }
    disconnectSourceEffects(current);
    disconnectSourceRenderer(current.renderer);
  }
}
