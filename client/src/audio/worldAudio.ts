import { soundAudioId } from './worldAudioIdentity';
import { hearingRadius } from '../state/gameState';
import { AudioEngine, type SpatialAudioPosition, type SpatialTransmissionResolver } from './audioEngine';
import type { WorldAcousticsMessage } from '../network/protocol';
import motionAudio from '../../../server/app/motion_audio.json';
export const WORLD_FOOTSTEP_GAIN = motionAudio.gain;

export type WorldSoundSource = SpatialAudioPosition & {
  itemId?: string; gain?: number; range?: number;
  sourceEnvironmentId?: string | null; listenerEnvironmentId?: string | null; localFeedback?: boolean;
  playbackId?: string;
  acousticAdmission?: 'accepted' | 'denied';
  acousticPlan?: WorldAcousticsMessage['upserts'][number] | null;
};

type LeaseDependencies = {
  sendInterest: (playbackId: string, action: 'begin' | 'release') => boolean;
  applyPlans: (message: WorldAcousticsMessage) => void;
};

/** Own one explicit server lease across decoding and an entire sound sequence. */
export class WorldAudioRouter {
  private readonly active = new Map<string, AbortController>();

  constructor(private readonly audio: AudioEngine,
    private readonly getListenerPosition: () => SpatialAudioPosition,
    private readonly isWorldLayerEnabled: () => boolean,
    resolveTransmission: SpatialTransmissionResolver,
    private readonly leases: LeaseDependencies,
  ) {
    this.audio.setSpatialTransmissionResolver(resolveTransmission);
  }

  playSample(url: string, source: WorldSoundSource): void {
    void this.playSequence([url], source);
  }

  async playSequence(urls: string[], source: WorldSoundSource): Promise<void> {
    const id = source.playbackId;
    if (!id || this.active.has(id)) return;
    if (source.acousticAdmission !== 'accepted') return;
    if (!source.acousticPlan || !this.isWorldLayerEnabled() || !urls[0]) {
      this.sendInterest(id, 'release');
      return;
    }
    const controller = new AbortController();
    this.active.set(id, controller);
    const position = { ...source.acousticPlan, acousticAnchorId: source.acousticPlan.id, ...(source.itemId ? { itemId: source.itemId } : {}) };

    try {
      this.leases.applyPlans({ type: 'world_acoustics', reset: false, upserts: [source.acousticPlan], removedIds: [] });
      // Send immediately, before either context initialization or asset decoding starts.
      if (!this.sendInterest(id, 'begin')) return;
      for (const url of urls) {
        if (!url || controller.signal.aborted || !this.isWorldLayerEnabled()) break;
        const played = await this.audio.playOwnedSpatialSample(url, position, this.getListenerPosition(),
          source.gain ?? 1, source.range ?? hearingRadius, controller.signal);
        if (!played) break;
      }
    } catch {
      // Playback failure still ends the complete owned sequence lease.
    } finally {
      this.release(id);
    }
  }

  /** Cancel pending decoding and active playback on layer, world or session teardown. */
  cleanup(): void {
    for (const id of Array.from(this.active.keys())) this.release(id);
  }

  /** A claim can be denied if the connection stalled beyond pending admission lifetime. */
  interestResult(playbackId: string, accepted: boolean): void {
    if (!accepted) this.release(playbackId, false);
  }

  private release(id: string, notifyServer = true): void {
    const controller = this.active.get(id);
    if (!controller) return;
    this.active.delete(id);
    controller.abort();
    if (notifyServer) this.sendInterest(id, 'release');
    this.leases.applyPlans({ type: 'world_acoustics', reset: false, upserts: [], removedIds: [soundAudioId(id)] });
  }

  private sendInterest(id: string, action: 'begin' | 'release'): boolean {
    try { return this.leases.sendInterest(id, action); } catch { return false; }
  }
}
