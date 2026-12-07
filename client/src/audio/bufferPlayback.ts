type BufferPlaybackOptions = {
  loop?: boolean;
  signal?: AbortSignal;
  prepare?: () => void;
  release: () => void;
};

/** Own one decoded buffer instance from graph construction through completion. */
export function startBufferPlayback(context: AudioContext, buffer: AudioBuffer, input: AudioNode, options: BufferPlaybackOptions) {
  const { loop = false, signal, prepare, release } = options;
  let source: AudioBufferSourceNode | undefined;
  let completed = false;
  let resolveEnded: () => void = () => {};
  const finished = new Promise<void>(resolve => { resolveEnded = resolve; });
  const finish = () => {
    if (completed) return;
    completed = true;
    signal?.removeEventListener('abort', stop);
    try { source?.disconnect(); }
    finally { try { release(); } finally { resolveEnded(); } }
  };
  const stop = () => {
    if (completed) return;
    try { source?.stop(); } finally { finish(); }
  };

  try {
    source = context.createBufferSource();
    source.buffer = buffer;
    source.loop = loop;
    source.connect(input);
    prepare?.();
    if (signal?.aborted) { finish(); return null; }
    source.onended = finish;
    signal?.addEventListener('abort', stop, { once: true });
    source.start();
    return { finished, stop };
  } catch (error) {
    finish();
    throw error;
  }
}
