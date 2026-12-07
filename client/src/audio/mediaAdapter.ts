/** Element playback is independent of spatial instances and their ownership. */
export type MediaAdapter = {
  element: HTMLAudioElement;
  source: MediaElementAudioSourceNode;
  play: () => Promise<void>;
  pause: () => void;
  seek: (seconds: number) => void;
  setRate: (rate: number, preservePitch: boolean) => void;
  dispose: () => void;
};

type ElementOptions = { loop?: boolean; preload?: 'none' | 'metadata' | 'auto'; reset?: boolean };

/** Configure URL and stream elements before assigning their media resource. */
export function createAudioElement(media: string | MediaStream, options: ElementOptions = {}) {
  const element = new Audio();
  element.preload = options.preload ?? 'none';
  element.loop = options.loop ?? false;
  if (typeof media === 'string') {
    element.crossOrigin = 'anonymous';
    element.src = media;
  } else {
    element.muted = true;
    element.srcObject = media;
  }
  const dispose = () => {
    element.pause();
    if (typeof media !== 'string') element.srcObject = null;
    else if (options.reset) {
      try { element.removeAttribute('src'); element.load(); } catch { /* Browser may already have detached the element. */ }
    } else element.src = '';
  };
  return { element, dispose };
}

export function createMediaAdapter(context: AudioContext, url: string, options: ElementOptions): MediaAdapter {
  const { element, dispose: clearElement } = createAudioElement(url, options);
  let disposed = false;
  let source: MediaElementAudioSourceNode;
  try { source = context.createMediaElementSource(element); } catch (error) { clearElement(); throw error; }
  return {
    element, source,
    play: () => disposed ? Promise.reject(new Error('Playback has been disposed')) : element.play(),
    pause: () => element.pause(),
    seek: seconds => { if (!disposed) element.currentTime = seconds; },
    setRate: (rate, preservePitch) => {
      if (disposed) return;
      const target = element as HTMLAudioElement & { mozPreservesPitch?: boolean; webkitPreservesPitch?: boolean };
      if ('preservesPitch' in target) target.preservesPitch = preservePitch;
      if ('mozPreservesPitch' in target) target.mozPreservesPitch = preservePitch;
      if ('webkitPreservesPitch' in target) target.webkitPreservesPitch = preservePitch;
      if (Math.abs(element.playbackRate - rate) > 0.001) element.playbackRate = rate;
    },
    dispose: () => {
      if (disposed) return;
      disposed = true;
      clearElement();
      try { source.disconnect(); } catch { /* Already disconnected by adapter teardown. */ }
    },
  };
}
