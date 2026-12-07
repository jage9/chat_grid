import { describe, expect, it } from 'vitest';
import type { WorldItem } from '../state/gameState';
import { resolveWorldItemSourcePosition } from './worldItemPosition';
import {
  worldItemAcousticZoneId,
} from './acousticZones';

function elevator(state: string, currentZ = 0): WorldItem {
  return {
    id: 'car-1',
    type: 'elevator',
    title: 'Elevator',
    x: 10,
    y: 10,
    z: 0,
    createdBy: 'user-1',
    updatedBy: 'user-1',
    createdAt: 1,
    updatedAt: 1,
    version: 1,
    capabilities: [],
    params: { state, currentZ },
    occupiedOffsets: [{ x: 0, y: 0 }],
  };
}

describe('acoustic placement identities', () => {
  it('places a multi-floor item on the listener-connected landing', () => {
    const car = elevator('door_open', 40);
    car.params.floorZs = [0, 40];
    const state = { player: { id: 'local', z: 40, acousticZoneId: 'floor:40' }, world: { peers: new Map() } };
    expect(worldItemAcousticZoneId(car, state, resolveWorldItemSourcePosition(car, state.player.z).z)).toBe('floor:40');
    const carried = { ...car, carrierId: 'rider' };
    state.world.peers.set('rider', { acousticZoneId: 'elevator:other' });
    expect(worldItemAcousticZoneId(carried, state)).toBe('elevator:other');
  });
});
