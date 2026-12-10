import { describe, expect, it } from 'vitest';
import { itemListRows } from './itemListRows';
import type { ReadoutEntry } from './worldReadouts';

const row = (id: string): ReadoutEntry => ({ id, label: id, x: 0, y: 0, z: 0, location: '', direction: '', carrying: '', description: id });
const item = (id: string, carrierId: string | null) => ({ id, title: id, carrierId, x: 0, y: 0, z: 0 });

describe('itemListRows', () => {
  it('adds an item that arrives in hand while the inventory is open, after the grid order, and drops one let go', () => {
    const items = new Map([['lamp', item('lamp', 'me')], ['ticket', item('ticket', null)], ['gift', item('gift', 'me')]]);
    expect(itemListRows('held', [row('lamp'), row('ticket')], items, 'me').map(r => r.id)).toEqual(['lamp', 'gift']);
  });

  it('drops a ground item someone picks up while the item list is open', () => {
    const items = new Map([['box', item('box', null)], ['clock', item('clock', 'peer')]]);
    expect(itemListRows('items', [row('clock'), row('box'), row('gone')], items, 'me').map(r => r.id)).toEqual(['box']);
  });
});
