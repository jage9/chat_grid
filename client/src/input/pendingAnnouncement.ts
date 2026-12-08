const PENDING_DELAY_MS = 500;
const PROGRESS_INTERVAL_MS = 2000;

/** Announce a request only when the user is still waiting after half a second. */
export function createPendingAnnouncement(status: (message: string) => void) {
  let timeout: ReturnType<typeof setTimeout> | undefined;
  let lastSpokenAt: number | undefined;

  function cancel(): void {
    clearTimeout(timeout);
    timeout = undefined;
    lastSpokenAt = undefined;
  }

  function start(message: string, stillPending: () => boolean): void {
    cancel();
    timeout = setTimeout(() => {
      timeout = undefined;
      if (!stillPending()) return;
      status(message);
      lastSpokenAt = Date.now();
    }, PENDING_DELAY_MS);
  }

  /** Report a long task's progress after its start message was spoken, at most every two seconds. */
  function progress(message: string): void {
    if (lastSpokenAt === undefined || Date.now() - lastSpokenAt < PROGRESS_INTERVAL_MS) return;
    status(message);
    lastSpokenAt = Date.now();
  }

  return { start, cancel, progress };
}
