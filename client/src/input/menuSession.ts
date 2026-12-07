import type { ListControlResult } from './listController';
import { createMenuCursor } from './menuCursor';

export type MenuEntry = { id: string; label: string; tooltip?: string; disabled?: boolean; unavailableReason?: string };

/** Own a nested menu request and its stable selection independently of its domain. */
export function createMenuSession<Request, Row extends MenuEntry>(config: {
  rows: (request: Request) => readonly Row[];
  title: (request: Request) => string;
  announce: (title: string, label: string) => void;
  status: (message: string) => void;
  blip: () => void;
  enter: () => void;
  tooltip?: (row: Row, request: Request) => string | undefined;
  searchLabel?: (row: Row) => string;
  emptyLabel?: string;
  helpBlip?: () => void;
  pageKeys?: boolean;
}) {
  let request: Request | null = null;
  const cursor = createMenuCursor();
  function announce() {
    if (request !== null) config.announce(config.title(request), config.rows(request)[cursor.index]?.label ?? config.emptyLabel ?? 'No options available.');
  }
  return {
    get request() { return request; },
    selected() {
      if (request === null) return undefined;
      const rows = config.rows(request);
      cursor.reconcile(rows);
      return rows[cursor.index];
    },
    open(next: Request, selectedId?: string, policy: { announce?: boolean } = {}) {
      request = next;
      cursor.open(config.rows(next), selectedId);
      config.enter();
      if (policy.announce !== false) announce();
    },
    close(owner: Request): boolean {
      if (request !== owner) return false;
      request = null;
      return true;
    },
    take(): Request | null {
      const active = request;
      request = null;
      return active;
    },
    refresh(owner: Request, next: Request, policy: { announce?: boolean } = {}): boolean {
      if (request !== owner) return false;
      cursor.reconcile(config.rows(next));
      request = next;
      if (policy.announce !== false) announce();
      return true;
    },
    handle(code: string, key: string): ListControlResult {
      if (request === null) return { type: 'none' };
      const rows = config.rows(request);
      if (code === 'Escape') return { type: 'cancel' };
      if (rows.length === 0) return { type: 'none' };
      if (config.pageKeys && (code === 'PageUp' || code === 'PageDown')) {
        cursor.reconcile(rows);
        const step = Math.min(10, Math.max(1, rows.length - 1));
        cursor.selectIndex((cursor.index + (code === 'PageUp' ? -step : step) + rows.length) % rows.length);
        config.status(rows[cursor.index].label); config.blip();
        return { type: 'move', index: cursor.index, reason: 'arrow' };
      }
      const active = request;
      const control = cursor.handle(code, key, rows, {
        label: row => row.label, searchLabel: config.searchLabel,
        tooltip: row => config.tooltip?.(row, active) ?? row.tooltip,
        updateStatus: config.status, blip: config.blip, helpBlip: config.helpBlip,
      });
      if (control.type === 'select' && rows[cursor.index].disabled) {
        config.status(rows[cursor.index].unavailableReason ?? 'This option is unavailable.');
        return { type: 'none' };
      }
      return control;
    },
  };
}
