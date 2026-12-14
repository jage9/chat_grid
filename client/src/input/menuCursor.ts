import { handleMenuRowKey, restoreMenuRowIndex } from './listController';

export type MenuCursor = ReturnType<typeof createMenuCursor>;

/** Stable selection shared by menus with domain-owned transactions. Rows are snapshotted before refresh. */
export function createMenuCursor() {
  let index = 0;
  let rows: readonly { id: string; label?: string }[] = [];
  return {
    get index() { return index; },
    get selectedId() { return rows[index]?.id; },
    selectIndex(value: number): void { index = Math.max(0, Math.min(value, rows.length - 1)); },
    open(next: readonly { id: string }[], selectedId?: string): void {
      index = restoreMenuRowIndex(next, selectedId, 0); rows = [...next];
    },
    reconcile(next: readonly { id: string }[], selectedId = rows[index]?.id): void {
      index = restoreMenuRowIndex(next, selectedId, index);
      rows = [...next];
    },
    handle<T extends { id: string }>(code: string, key: string, next: readonly T[],
      feedback: Parameters<typeof handleMenuRowKey<T>>[4] & { onUnavailable?: () => void }) {
      const previous = rows[index];
      const current = restoreMenuRowIndex(next, previous?.id, index);
      const removed = previous && previous.id !== next[current]?.id;
      // Only a deliberate selection or help request can acknowledge the replacement.
      if (removed && (code === 'Enter' || code === 'Space')) {
        rows = [...next];
        index = current;
        if (feedback.onUnavailable) feedback.onUnavailable();
        else {
          const message = `${previous.label || 'That option'} is no longer available.`;
          feedback.updateStatus(next[index] ? `${message} ${feedback.label(next[index])}` : message);
        }
        return { type: 'none' } as const;
      }
      const result = handleMenuRowKey(code, key, next, current, feedback);
      // Modifiers and unmatched initials leave the missing selection pending.
      if (removed && result.type === 'none') return result;
      rows = [...next];
      index = result.type === 'move' ? result.index : current;
      return result;
    },
    reset(): void { index = 0; rows = []; },
  };
}
