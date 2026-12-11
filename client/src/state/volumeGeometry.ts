/** Inclusive canonical bounds shared by volumes and rectangular item footprints. */
export type VolumeBounds = {
  startX: number; startY: number; startZ: number;
  endX: number; endY: number; endZ: number;
};

/** Whether a horizontal floor slice intersects the inclusive vertical bounds. */
export function isVolumeOnFloor(bounds: Pick<VolumeBounds, 'startZ' | 'endZ'>, z: number): boolean {
  return bounds.startZ <= z && z <= bounds.endZ;
}

/** Clamp a precise listener to valid ordered bounds without rounding fractional positions. */
export function nearestVolumePoint(bounds: VolumeBounds, point: { x: number; y: number; z: number }): { x: number; y: number; z: number } | null {
  if (![bounds.startX, bounds.startY, bounds.startZ, bounds.endX, bounds.endY, bounds.endZ, point.x, point.y, point.z].every(Number.isFinite)
    || bounds.startX > bounds.endX || bounds.startY > bounds.endY || bounds.startZ > bounds.endZ) return null;
  return {
    x: Math.max(bounds.startX, Math.min(bounds.endX, point.x)),
    y: Math.max(bounds.startY, Math.min(bounds.endY, point.y)),
    z: Math.max(bounds.startZ, Math.min(bounds.endZ, point.z)),
  };
}
