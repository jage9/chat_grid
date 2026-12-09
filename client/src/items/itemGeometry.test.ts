import { describe, expect, it } from 'vitest';
import {
  getNearestItemPosition,
  isItemOnFloor,
  itemOccupiesPosition,
} from './itemGeometry';
import type { WorldItem } from '../state/gameState';
import { resolveWorldItemSourcePosition } from '../audio/worldItemPosition';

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

  it('spans its height and ignores an unowned floorZs parameter', () => {
    const item = { ...multiSquareItem(), endZ: 40, params: { floorZs: [0, 40] } };
    expect(isItemOnFloor(item, 20)).toBe(true);
    expect(resolveWorldItemSourcePosition(item, 12).z).toBe(12);
  });
});
