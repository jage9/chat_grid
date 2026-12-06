import { describe, expect, it } from 'vitest';
import type { WallStructure } from './gameState';
import { wallContainsEdge } from './structureGeometry';

function wall(overrides: Partial<WallStructure> = {}): WallStructure {
  return {
    id: 'wall-1',
    floorZ: 0,
    startX: 2,
    startY: 3,
    orientation: 'horizontal',
    length: 3,
    title: 'Wall',
    movementBlocked: true,
    soundTransmission: 0,
    occlusionLowpassHz: 800,
    height: 40,
    preset: 'brick',
    contactSound: '/sounds/wall.ogg',
    ...overrides,
  };
}

describe('wall structure geometry', () => {
  it('expands a wall run into its covered edges', () => {
    const run = wall();
    expect(wallContainsEdge(run, 'horizontal', 2, 3)).toBe(true);
    expect(wallContainsEdge(run, 'horizontal', 4, 3)).toBe(true);
    expect(wallContainsEdge(run, 'horizontal', 5, 3)).toBe(false);
  });
});
