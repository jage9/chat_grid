import type { WorldItem } from '../../state/gameState';

/**
 * Floor hooks for a test package that serves the heights listed in `params.floorZs`,
 * exercising the package geometry contract now that no installed package uses it.
 */
function stops(item: WorldItem): number[] {
  return (Array.isArray(item.params.floorZs) ? item.params.floorZs : [])
    .filter(value => (typeof value === 'number' || (typeof value === 'string' && value.trim())) && Number.isFinite(Number(value)))
    .map(Number);
}

export const liftGeometry = {
  isOnFloor: (item: WorldItem, z: number) => stops(item).includes(z),
  nearestFloor: (item: WorldItem, z: number) => stops(item).reduce<number | undefined>(
    (nearest, stop) => nearest === undefined || Math.abs(stop - z) < Math.abs(nearest - z) ? stop : nearest, undefined),
};
