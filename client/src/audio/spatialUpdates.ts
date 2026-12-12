/**
 * Batch one dispatch before playback reads the scene. Each pass rechecks live
 * deadlines, so the earliest wake-up covers all sources and drops retired ones.
 */
export function createSpatialUpdates(update: () => void) {
  let queued = false;
  let timer: ReturnType<typeof setTimeout> | undefined;
  let due = Infinity;

  function cancel() {
    queued = false;
    clearTimeout(timer);
    timer = undefined;
    due = Infinity;
  }

  function run() {
    cancel();
    update();
  }

  function request(delay = 0) {
    if (queued) return;
    if (delay > 0) {
      const next = performance.now() + delay;
      if (next >= due) return;
      clearTimeout(timer);
      due = next;
      timer = setTimeout(run, delay);
      return;
    }
    queued = true;
    queueMicrotask(() => { if (queued) run(); });
  }

  return { request, cancel, interpolate: () => request(33) };
}
