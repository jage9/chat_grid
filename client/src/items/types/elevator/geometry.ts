import type { WorldItem } from '../../../state/gameState';

function finiteHeight(value: unknown): number | undefined {
  if (typeof value !== 'number' && (typeof value !== 'string' || !value.trim())) return undefined;
  const height = Number(value);
  return Number.isFinite(height) ? height : undefined;
}

function servedStops(item: WorldItem): readonly unknown[] | undefined {
  return Array.isArray(item.params.floorZs) ? item.params.floorZs : undefined;
}

/** A shaft is visible only at an explicitly served floor. */
export function elevatorServesFloor(item: WorldItem, z: number): boolean | undefined {
  return servedStops(item)?.some(value => finiteHeight(value) === z);
}

/** Use the closest served stop, preserving published order on ties. */
export function nearestElevatorStop(item: WorldItem, z: number): number | undefined {
  let nearest: number | undefined;
  for (const value of servedStops(item) ?? []) {
    const stop = finiteHeight(value);
    if (stop !== undefined && (nearest === undefined || Math.abs(stop - z) < Math.abs(nearest - z))) nearest = stop;
  }
  return nearest;
}

/** Return the last completed stop recorded in the authoritative item projection. */
export function elevatorParkedHeight(item: WorldItem): number | undefined {
  return finiteHeight(item.params.currentZ);
}

/** Place cabin audio at the live car height, falling back to its completed stop. */
export function elevatorCarPosition(item: WorldItem): { x: number; y: number; z: number } {
  return { x: item.x, y: item.y, z: finiteHeight(item.elevatorTravelZ) ?? elevatorParkedHeight(item) ?? item.z };
}
