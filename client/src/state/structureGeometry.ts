import type { WallStructure } from './gameState';

/** Return whether one wall run contains a canonical unit edge. */
export function wallContainsEdge(
  wall: WallStructure,
  orientation: WallStructure['orientation'],
  lineX: number,
  lineY: number,
): boolean {
  if (wall.orientation !== orientation) return false;
  if (orientation === 'horizontal') {
    return wall.startY === lineY && lineX >= wall.startX && lineX < wall.startX + wall.length;
  }
  return wall.startX === lineX && lineY >= wall.startY && lineY < wall.startY + wall.length;
}
