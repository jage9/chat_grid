import type { WorldItem } from '../state/gameState';

export type EmitterTimelinePosition =
  | { kind: 'play'; mediaSeconds: number }
  | { kind: 'gap'; waitSeconds: number };

/** Map the grid's elapsed wall clock to a recording position or loop gap. */
export function emitterTimelinePosition(
  elapsedMs: number,
  receiptAgeMs: number,
  initialDelaySeconds: number,
  durationSeconds: number,
  playbackRate: number,
  loopDelaySeconds: number,
): EmitterTimelinePosition | null {
  if (![elapsedMs, receiptAgeMs, initialDelaySeconds, durationSeconds, playbackRate, loopDelaySeconds].every(Number.isFinite)
    || durationSeconds <= 0 || playbackRate <= 0) return null;
  const elapsedSeconds = Math.max(0, (elapsedMs + receiptAgeMs) / 1000);
  const initialDelay = Math.max(0, initialDelaySeconds);
  const trackWallSeconds = durationSeconds / playbackRate;
  const loopDelay = Math.max(0, loopDelaySeconds);
  let sinceFirstStart = elapsedSeconds - initialDelay;
  if (sinceFirstStart < 0) return { kind: 'gap', waitSeconds: -sinceFirstStart };
  if (sinceFirstStart < trackWallSeconds) {
    return { kind: 'play', mediaSeconds: sinceFirstStart * playbackRate };
  }
  sinceFirstStart -= trackWallSeconds;
  const cycleWallSeconds = trackWallSeconds + loopDelay;
  const phase = cycleWallSeconds > 0 ? sinceFirstStart % cycleWallSeconds : 0;
  if (phase < loopDelay) return { kind: 'gap', waitSeconds: loopDelay - phase };
  return { kind: 'play', mediaSeconds: (phase - loopDelay) * playbackRate };
}

/** Return the grid-selected source, or a direct recording/station path, to play where the item stands. */
export function resolveItemEmitSound(item: WorldItem): string {
  // A transmitter with local playback off plays only from the channel's outputs.
  if (item.params.channelSend && item.params.channelLocal === false) return '';
  return resolveTransmittedSound(item);
}

/** What an item plays, wherever it is heard from: where it stands, or a channel's outputs. */
export function resolveTransmittedSound(item: WorldItem): string {
  if (item.soundPlayback) return item.soundPlayback.url ?? '';
  const rawSound = String(item.params.emitSound ?? item.emitSound ?? '').trim();
  if (!rawSound || ['none', 'off'].includes(rawSound.toLowerCase()) || rawSound.startsWith('sound:')) return '';
  return rawSound;
}

/** Media lives on the current item selection, even when two picks share a URL. */
export function playbackSourceKey(item: Pick<WorldItem, 'id' | 'soundPlayback'>, url: string): string {
  const sequence = item.soundPlayback?.sequence;
  return sequence == null ? url : JSON.stringify([item.id, sequence, url]);
}

/** Track the grid's finite playhead on entry and after interruption. */
export function seekToPlaylistPlayhead(element: HTMLAudioElement, item: Pick<WorldItem, 'soundPlayback' | 'soundPlaybackReceivedAt'>): () => void {
  const selection = item.soundPlayback;
  if (selection?.kind !== 'playlist' || !selection.sequence || selection.entryKind !== 'recording') return () => {};
  const receivedAt = item.soundPlaybackReceivedAt ?? performance.now();
  const applySeek = () => {
    if (!Number.isFinite(element.duration) || element.duration <= 0) return;
    const age = Math.max(0, performance.now() - receivedAt);
    const time = Math.min((selection.elapsedMs + age) / 1000, Math.max(0, element.duration - 0.01));
    if (Math.abs(element.currentTime - time) < 0.2) return;
    try {
      element.currentTime = time;
    } catch {
      // A source can change seekability as metadata loads.
    }
  };
  if (element.readyState >= 1) applySeek();
  else element.addEventListener('loadedmetadata', applySeek, { once: true });
  element.addEventListener('playing', applySeek);
  return () => {
    element.removeEventListener('loadedmetadata', applySeek);
    element.removeEventListener('playing', applySeek);
  };
}
