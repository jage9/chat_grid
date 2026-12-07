import type { WorldItem } from '../state/gameState';
import { getItemGeometryHooks } from './types/behaviorRegistry';

/** Return whether the item's footprint includes the requested floor. */
export function isItemOnFloor(item: WorldItem, z: number): boolean {
  return getItemGeometryHooks(item.type)?.isOnFloor?.(item, z) ?? (item.z <= z && z <= (item.endZ ?? item.z));
}

/** Resolve the closest occupied height, using the package's geometry when provided. */
export function nearestItemFloor(item: WorldItem, z: number): number {
  return getItemGeometryHooks(item.type)?.nearestFloor?.(item, z) ?? Math.max(item.z, Math.min(item.endZ ?? item.z, z));
}

/** Return whether an item footprint occupies a world cell on a floor. */
export function itemOccupiesPosition(item: WorldItem, x: number, y: number, z: number): boolean {
  if (!isItemOnFloor(item, z)) return false;
  if (hasItemBounds(item)) {
    return item.x <= x && x <= (item.endX ?? item.x) && item.y <= y && y <= (item.endY ?? item.y);
  }
  return item.occupiedOffsets.some(offset => item.x + offset.x === x && item.y + offset.y === y);
}

/** Return the occupied horizontal item cell nearest to a listener. */
export function getNearestItemPosition(item: WorldItem, x: number, y: number): { x: number; y: number } {
  if (hasItemBounds(item)) {
    return { x: Math.max(item.x, Math.min(item.endX ?? item.x, x)), y: Math.max(item.y, Math.min(item.endY ?? item.y, y)) };
  }
  let nearest = { x: item.x, y: item.y };
  let nearestDistance = Infinity;
  for (const offset of item.occupiedOffsets) {
    const candidate = { x: item.x + offset.x, y: item.y + offset.y };
    const distance = Math.hypot(candidate.x - x, candidate.y - y);
    if (distance < nearestDistance) {
      nearest = candidate;
      nearestDistance = distance;
    }
  }
  return nearest;
}

/** Whether an instance supplies a compact rectangular footprint. */
export function hasItemBounds(item: WorldItem): boolean {
  return item.endX !== undefined || item.endY !== undefined || item.endZ !== undefined;
}

/** Return the inclusive bounds, using the anchor wherever an endpoint is omitted. */
export function itemBounds(item: WorldItem): { startX: number; startY: number; startZ: number; endX: number; endY: number; endZ: number } {
  return { startX: item.x, startY: item.y, startZ: item.z, endX: item.endX ?? item.x, endY: item.endY ?? item.y, endZ: item.endZ ?? item.z };
}
