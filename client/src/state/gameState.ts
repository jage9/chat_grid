import { createPlayerState, type PlayerState } from './playerState';
import { createSessionState, type SessionState } from './sessionState';
import { createInterfaceState, type InterfaceState } from './interfaceState';
export type { Player, PeerState } from './playerState';
export type { TextPolicy } from './sessionState';
export type { GameMode, SelectionContext } from './interfaceState';
import { createWorldState, type WorldState } from './worldState';
import defaultHearingRadius from '../../../server/app/default_hearing_radius.json';

export const GRID_SIZE = 41;

export let hearingRadius = defaultHearingRadius;

/** Install the current grid's distance scale before presenting world audio. */
export function setGridHearingRadius(value: number | undefined): void {
  hearingRadius = value ?? defaultHearingRadius;
}
export const MOVE_COOLDOWN_MS = 200;

export type ItemType = string;

/** Wire entities derive from their validated domain schemas; only receipt time is device-owned. */
export type WorldItem = import('zod').infer<typeof import('../network/protocol').itemSchema> & {
  soundPlaybackReceivedAt?: number;
};
export type AmbianceRegion = import('zod').infer<typeof import('../network/worldProtocol').ambianceRegionSchema>;
export type NamedRegion = import('zod').infer<typeof import('../network/worldProtocol').namedRegionSchema>;

/** Ordered endpoints of a one-square-wide moving sidewalk. */
export type Travelator = NamedRegion & { secondsPerSquare?: number };

/** A straight walkable flight between two platform elevations. */
export type Incline = import('zod').infer<typeof import('../network/protocol').inclineSchema>;

export type AmbianceType = { id: string; title: string; url: string };

export type WallDoor = import('zod').infer<typeof import('../network/protocol').doorSchema>;

export type WallStructure = import('zod').infer<typeof import('../network/worldProtocol').wallStructureSchema>;

export type StructurePreset = Omit<WallStructure, 'id' | 'floorZ' | 'startX' | 'startY' | 'orientation' | 'length' | 'preset' | 'doors'> & {
  id: string;
};

/** Compose focused projection owners while preserving the existing controller-facing shape. */
export type GameState = WorldState & PlayerState & SessionState & InterfaceState;

export function createInitialState(): GameState {
  return { ...createWorldState(), ...createPlayerState(), ...createSessionState(), ...createInterfaceState() };
}

export function isItemOnFloor(item: WorldItem, z: number): boolean {
  const floorZs = item.params.floorZs;
  return Array.isArray(floorZs)
    ? floorZs.some((floorZ) => Number(floorZ) === z)
    : item.z <= z && z <= (item.endZ ?? item.z);
}

/** Returns whether an item footprint occupies a world cell on a floor. */
export function itemOccupiesPosition(item: WorldItem, x: number, y: number, z: number): boolean {
  if (!isItemOnFloor(item, z)) return false;
  if (hasItemBounds(item)) {
    return item.x <= x && x <= (item.endX ?? item.x) && item.y <= y && y <= (item.endY ?? item.y);
  }
  return item.occupiedOffsets.some((offset) => item.x + offset.x === x && item.y + offset.y === y);
}

/** Returns the occupied item cell nearest to a listener position. */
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

/** Inclusive bounds; old items retain their anchor as the endpoint. */
export function itemBounds(item: WorldItem): { startX: number; startY: number; startZ: number; endX: number; endY: number; endZ: number } {
  return { startX: item.x, startY: item.y, startZ: item.z, endX: item.endX ?? item.x, endY: item.endY ?? item.y, endZ: item.endZ ?? item.z };
}
