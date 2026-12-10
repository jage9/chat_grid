/**
 * Chat and system lines as a polite, append-only live log.
 *
 * Each message is a new entry, so a screen reader finishes one before the
 * next rather than having it replaced. Only the newest entry is shown on the
 * page; older ones are hidden and the oldest removed past `limit`. The log
 * announces additions only, so hiding and removing entries stays silent.
 */
export function createChatLog(log: HTMLElement, limit = 50) {
  return {
    append(message: string): void {
      const entry = log.ownerDocument.createElement('p');
      entry.textContent = message;
      log.append(entry);
      while (log.childElementCount > limit) log.firstElementChild?.remove();
    },
    reset(): void {
      log.replaceChildren();
    },
  };
}
