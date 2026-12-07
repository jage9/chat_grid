import { handleMenuRowKey, restoreMenuRowIndex } from './listController';

export type MenuCursor = ReturnType<typeof createMenuCursor>;

/** Stable selection shared by menus with domain-owned transactions. Rows are snapshotted before refresh. */
export function createMenuCursor() {
  let index = 0;
  let rows: readonly { id: string }[] = [];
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
      feedback: Parameters<typeof handleMenuRowKey<T>>[4]) {
      this.reconcile(next);
      const result = handleMenuRowKey(code, key, next, index, feedback);
      if (result.type === 'move') index = result.index;
      return result;
    },
    reset(): void { index = 0; rows = []; },
  };
}
