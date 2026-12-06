import { expect, it, vi } from 'vitest';
import { createMenuCursor } from './menuCursor';
it('restores stable row identity after callers mutate their list in place', () => {
  const cursor = createMenuCursor();
  const rows = [{ id: 'a', label: 'A' }, { id: 'b', label: 'B' }];
  const feedback = { label: (row: typeof rows[number]) => row.label, tooltip: () => '', updateStatus: vi.fn(), blip: vi.fn() };
  cursor.handle('ArrowDown', 'ArrowDown', rows, feedback);
  expect(cursor.index).toBe(1);
  rows.reverse();
  cursor.handle('Space', ' ', rows, feedback);
  expect(cursor.index).toBe(0);
  rows.splice(0, 1);
  cursor.reconcile(rows);
  expect(cursor.index).toBe(0);
});
