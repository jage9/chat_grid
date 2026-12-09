import { describe, expect, it } from 'vitest';
import type { WorldItem } from '../state/gameState';
import { resolveWorldItemSourcePosition } from './worldItemPosition';
import {
  worldItemAcousticZoneId,
} from './acousticZones';

function radio(): WorldItem {
  return {
    id: 'radio-1',
    type: 'radio_station',
    title: 'Radio',
    x: 10,
    y: 10,
    z: 40,
    createdBy: 'user-1',
    updatedBy: 'user-1',
    createdAt: 1,
    updatedAt: 1,
    version: 1,
    capabilities: [],
    params: {},
    occupiedOffsets: [{ x: 0, y: 0 }],
  };
}

describe('acoustic placement identities', () => {
  it('places an item on its floor, and a carried one in its carrier zone', () => {
    const car = radio();
    const state = { player: { id: 'local', z: 40, acousticZoneId: 'floor:40' }, world: { peers: new Map() } };
    expect(worldItemAcousticZoneId(car, state, resolveWorldItemSourcePosition(car, state.player.z).z)).toBe('floor:40');
    const carried = { ...car, carrierId: 'rider' };
    state.world.peers.set('rider', { acousticZoneId: 'elevator:other' });
    expect(worldItemAcousticZoneId(carried, state)).toBe('elevator:other');
  });
});
