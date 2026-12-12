import { hearingRadius, type WorldItem } from '../state/gameState';
import { getNearestItemPosition, hasItemBounds, itemBounds, nearestItemFloor } from '../items/itemGeometry';
import type { AudioAdmissionBounds } from '../items/types/itemAudioIndex';

export type WorldItemSourcePosition = {
  x: number;
  y: number;
  z: number;
};

/** Resolve the nearest emitting point for a point item, bounded item, or multi-stop shaft. */
export function resolveWorldItemSourcePosition(
  item: WorldItem,
  listenerZ: number,
  listenerX?: number,
  listenerY?: number,
  anchor?: WorldItemSourcePosition,
): WorldItemSourcePosition {
  if (item.carrierId && anchor) return anchor;
  const position = hasItemBounds(item) && listenerX !== undefined && listenerY !== undefined
    ? getNearestItemPosition(item, listenerX, listenerY)
    : { x: item.x, y: item.y };
  return { ...position, z: nearestItemFloor(item, listenerZ) };
}

/** Use the playback source position to decide whether a listener is within preload range. */
export function itemInListenerRange(item: WorldItem, listener: WorldItemSourcePosition, range: number): boolean {
  const source = resolveWorldItemSourcePosition(item, listener.z, listener.x, listener.y);
  return Math.hypot(source.x - listener.x, source.y - listener.y, source.z - listener.z) <= range;
}

export function playbackRange(range: number): number {
  return Math.max(1, range || hearingRadius);
}

/** Expand the source's horizontal footprint for conservative audio candidate lookup. */
export function audioAdmissionBounds(item: WorldItem, reach: number): AudioAdmissionBounds {
  const { startX, startY, endX, endY } = itemBounds(item);
  return {
    minX: Math.min(startX, endX) - reach, minY: Math.min(startY, endY) - reach,
    maxX: Math.max(startX, endX) + reach, maxY: Math.max(startY, endY) + reach,
  };
}
