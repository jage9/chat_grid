import type { ReadoutEntry } from './worldReadouts';

type ListedItem = { id: string; title: string; carrierId?: string | null; x: number; y: number; z: number };

/**
 * The rows an open item list shows now: the grid's rows from when it opened, kept in their order,
 * reconciled with current world items. The inventory drops items no longer held and adds items
 * that arrived in hand since; the ground list drops items someone has since picked up.
 */
export function itemListRows(
  kind: 'items' | 'held',
  opened: readonly ReadoutEntry[],
  items: ReadonlyMap<string, ListedItem>,
  playerId: string | null,
): ReadoutEntry[] {
  if (kind === 'items') return opened.filter(row => { const item = items.get(row.id); return item !== undefined && !item.carrierId; });
  const held = (id: string) => playerId !== null && items.get(id)?.carrierId === playerId;
  const rows = opened.filter(row => held(row.id));
  const listed = new Set(opened.map(row => row.id));
  for (const item of items.values()) {
    if (listed.has(item.id) || !held(item.id)) continue;
    rows.push({ id: item.id, label: item.title, x: item.x, y: item.y, z: item.z, location: '', direction: 'held', carrying: '', description: item.title });
  }
  return rows;
}
