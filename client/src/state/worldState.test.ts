import { describe, expect, it, vi } from 'vitest';
import type { WorldItem } from './gameState';
import { WorldState } from './worldState';

function item(id = 'source'): WorldItem {
  return { id, type: 'test', title: 'Source', x: 1, y: 2, z: 0, params: {}, occupiedOffsets: [],
    capabilities: [], createdBy: 'author', updatedBy: 'author', createdAt: 0, updatedAt: 0, version: 1 };
}

describe('committed browser world state', () => {
  it('publishes a complete restored world once and retains the old records for cleanup', () => {
    const state = new WorldState(() => 50);
    state.upsert('items', item('old'));
    state.upsert('peers', { id: 'peer', nickname: 'Peer', x: 0, y: 0, z: 0, facingDeg: 0, acousticZoneId: 'floor:0' });
    state.upsert('platforms', { id: 'ground', name: 'Ground', startX: 0, startY: 0, endX: 40, endY: 40, z: 0 });
    const observe = vi.fn((change) => {
      expect([...state.items.keys()]).toEqual(['new']);
      expect([...state.regions.keys()]).toEqual(['room']);
      expect(change.previous.items.has('old')).toBe(true);
      expect(change.current.items.has('old')).toBe(false);
      expect(state.peers.has('peer')).toBe(true);
      expect(state.platforms.has('ground')).toBe(true);
    });
    const stop = state.subscribe(observe);
    state.replaceSnapshot({ items: [item('new')], regions: [{ id: 'room', name: 'Room', floorZ: 0, startX: 0, startY: 0, endX: 4, endY: 4 }] }, 'restore');
    expect(observe).toHaveBeenCalledOnce();
    stop();
    state.clear();
    expect(observe).toHaveBeenCalledOnce();
    expect(Object.values(state.snapshot).every(records => records.size === 0)).toBe(true);
  });

  it('starts a renewed session without stale peers or omitted geometry', () => {
    const state = new WorldState();
    state.upsert('peers', { id: 'stale', nickname: 'Old session', x: 0, y: 0, z: 0, facingDeg: 0, acousticZoneId: 'floor:0' });
    state.upsert('regions', { id: 'stale', name: 'Old grid', floorZ: 0, startX: 0, startY: 0, endX: 4, endY: 4 });
    state.replaceSnapshot({ items: [item()] }, 'welcome');
    expect(state.peers.size).toBe(0);
    expect(state.regions.size).toBe(0);
    expect(state.items.size).toBe(1);
  });

  it('retains the accepted item for change observers and preserves timeline receipt during presentation movement', () => {
    let now = 10;
    const state = new WorldState(() => now);
    state.upsert('items', item());
    const old = state.items.get('source')!;
    now = 100;
    state.upsert('items', { ...old, elevatorTravelZ: 12.5 });
    expect(old.elevatorTravelZ).toBeUndefined();
    expect(state.items.get('source')?.soundPlaybackReceivedAt).toBe(10);
    const observe = vi.fn(); state.subscribe(observe);
    state.upsert('items', { ...item(), title: 'Accepted edit' });
    expect(state.items.get('source')?.soundPlaybackReceivedAt).toBe(100);
    expect(observe).toHaveBeenCalledWith(expect.objectContaining({ kind: 'upsert', collection: 'items', previous: expect.objectContaining({ elevatorTravelZ: 12.5 }), current: expect.objectContaining({ title: 'Accepted edit' }) }));
    state.remove('items', 'source'); state.remove('items', 'source');
    expect(observe).toHaveBeenCalledTimes(2);
    expect(state.items.size).toBe(0);
  });
});
