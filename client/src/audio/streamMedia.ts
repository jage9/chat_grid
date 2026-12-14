import { createMediaAdapter, type MediaAdapter } from './mediaAdapter';
import { freshRadioPlaybackUrl } from './mediaUrl';

const streams = new WeakMap<AudioContext, Map<string, { adapter: MediaAdapter; users: number }>>();

/** Lease one station connection per context while keeping each output's graph independent. */
export function acquireStreamMedia(context: AudioContext, url: string): MediaAdapter {
  let entries = streams.get(context);
  if (!entries) { entries = new Map(); streams.set(context, entries); }
  let shared = entries.get(url);
  if (!shared) {
    shared = { adapter: createMediaAdapter(context, freshRadioPlaybackUrl(url), { loop: false, preload: 'metadata' }), users: 0 };
    entries.set(url, shared);
  }
  shared.users++;
  const { adapter } = shared;
  let released = false;
  return {
    element: adapter.element, source: adapter.source,
    play: () => released ? Promise.reject(new Error('Playback has been disposed')) : adapter.play(),
    // Playback recovery may pause a stalled connection before reloading it.
    pause: () => { if (!released) adapter.pause(); }, seek: () => {}, setRate: () => {},
    dispose: () => {
      if (released) return;
      released = true;
      if (--shared.users === 0) { entries.delete(url); adapter.dispose(); }
    },
  };
}
