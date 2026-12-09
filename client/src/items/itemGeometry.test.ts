import { describe, expect, it, vi } from 'vitest';
import {
  getNearestItemPosition,
  isItemOnFloor,
  itemOccupiesPosition,
} from './itemGeometry';
import type { WorldItem } from '../state/gameState';
import { resolveWorldItemSourcePosition } from '../audio/worldItemPosition';

vi.mock('./types/behaviorRegistry', async importOriginal => {
  const { liftGeometry } = await import('./types/testLiftGeometry');
  return { ...await importOriginal<typeof import('./types/behaviorRegistry')>(),
    getItemGeometryHooks: (type: string) => type === 'lift' ? liftGeometry : undefined };
});

function multiSquareItem(): WorldItem {
  return {
    id: 'large-item-1',
    type: 'test_large_item',
    title: 'Large item',
    x: 10,
    y: 10,
    z: 0,
    createdBy: 'u1',
    updatedBy: 'u1',
    createdAt: 1,
    updatedAt: 1,
    version: 1,
    capabilities: ['usable'],
    params: {},
    occupiedOffsets: [
      { x: 0, y: 0 },
      { x: 1, y: 0 },
      { x: 0, y: 1 },
      { x: 1, y: 1 },
    ],
  };
}

describe('floor-aware item footprints', () => {
  it('occupies every declared cell only on its floor', () => {
    const item = multiSquareItem();

    expect(itemOccupiesPosition(item, 11, 11, 0)).toBe(true);
    expect(itemOccupiesPosition(item, 11, 11, 40)).toBe(false);
    expect(itemOccupiesPosition(item, 12, 11, 0)).toBe(false);
  });

  it('finds the nearest occupied horizontal cell', () => {
    const item = multiSquareItem();

    expect(getNearestItemPosition(item, 12, 11)).toEqual({ x: 11, y: 11 });
  });

  it('uses package stops for floor membership and nearest emitting height', () => {
    const item = { ...multiSquareItem(), type: 'lift', z: -40, endZ: 40, params: { floorZs: ['-40', 40, 'invalid', null] } };

    expect(isItemOnFloor(item, -40)).toBe(true);
    expect(isItemOnFloor(item, 40)).toBe(true);
    expect(isItemOnFloor(item, 0)).toBe(false);
    expect(isItemOnFloor(item, 20)).toBe(false);
    expect(resolveWorldItemSourcePosition(item, 31).z).toBe(40);
    expect(resolveWorldItemSourcePosition(item, 0).z).toBe(-40);
  });

  it('uses compact bounds for an item type without floor hooks', () => {
    const item = { ...multiSquareItem(), endZ: 40, params: { floorZs: [0, 40] } };
    expect(isItemOnFloor(item, 20)).toBe(true);
    expect(resolveWorldItemSourcePosition(item, 12).z).toBe(12);
  });
});
