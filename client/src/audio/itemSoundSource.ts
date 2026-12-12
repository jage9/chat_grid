import type { WorldItem } from '../state/gameState';

/** Return the grid-selected source, or a direct recording/station path. */
export function resolveItemEmitSound(item: WorldItem): string {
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
  if (!selection?.sequence || selection.entryKind !== 'recording') return () => {};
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
