type BufferPlaybackOptions = {
  loop?: boolean;
  signal?: AbortSignal;
  prepare?: () => void;
  tailSeconds?: () => number;
  release: () => void;
};

/** Own one decoded buffer instance from graph construction through completion. */
export function startBufferPlayback(context: AudioContext, buffer: AudioBuffer, input: AudioNode, options: BufferPlaybackOptions) {
  const { loop = false, signal, prepare, release, tailSeconds } = options;
  let source: AudioBufferSourceNode | undefined;
  let completed = false;
  let stopping = false;
  let endedAt: number | undefined;
  let retirement: ReturnType<typeof setTimeout> | undefined;
  let resolveEnded: () => void = () => {};
  let resolveSourceEnded: (natural: boolean) => void = () => {};
  const finished = new Promise<void>(resolve => { resolveEnded = resolve; });
  const sourceEnded = new Promise<boolean>(resolve => { resolveSourceEnded = resolve; });
  const detach = () => {
    const node = source; source = undefined;
    if (node) { node.onended = null; node.disconnect(); }
  };
  const finish = () => {
    if (completed) return;
    completed = true;
    clearTimeout(retirement);
    signal?.removeEventListener('abort', stop);
    try { detach(); }
    finally { try { release(); } finally { resolveSourceEnded(false); resolveEnded(); } }
  };
  const retire = () => {
    if (completed) return;
    const tail = tailSeconds?.() ?? 0;
    // Retirement follows rendered audio time, including suspended contexts and
    // distance-delay changes while the source's final input is still in flight.
    const remaining = tail > 0 ? endedAt! + tail + 0.01 - context.currentTime : 0;
    if (context.state === 'closed' || remaining <= 0) { finish(); return; }
    retirement = setTimeout(retire, Math.max(10, remaining * 1000));
  };
  const naturalEnd = () => {
    if (completed || endedAt !== undefined) return;
    if (stopping) { finish(); return; }
    endedAt = context.currentTime;
    try { detach(); } catch { finish(); return; }
    resolveSourceEnded(true);
    retire();
  };
  const stop = () => {
    if (completed) return;
    stopping = true;
    try { source?.stop(); } finally { finish(); }
  };

  try {
    source = context.createBufferSource();
    source.buffer = buffer;
    source.loop = loop;
    source.connect(input);
    prepare?.();
    if (signal?.aborted) { finish(); return null; }
    source.onended = naturalEnd;
    signal?.addEventListener('abort', stop, { once: true });
    source.start();
    return { sourceEnded, finished, stop };
  } catch (error) {
    finish();
    throw error;
  }
}
