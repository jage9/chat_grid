import { InterfaceState } from './interfaceState';
import { SessionState } from './sessionState';
import { PlayerState } from './playerState';
import { WorldState } from './worldState';
import defaultHearingRadius from '../../../server/app/default_hearing_radius.json';
import type { BuilderProjection } from './builderCatalog';

export const GRID_SIZE = 41;

export let hearingRadius = defaultHearingRadius;

/** Install the current grid's distance scale before presenting world audio. */
export function setGridHearingRadius(value: number | undefined): void {
  hearingRadius = value ?? defaultHearingRadius;
}
export const MOVE_COOLDOWN_MS = 200;

export type ItemType = string;

export type WorldItem = {
  id: string;
  type: ItemType;
  title: string;
  x: number;
  y: number;
  z: number;
  endX?: number;
  endY?: number;
  endZ?: number;
  createdBy: string;
  updatedBy: string;
  createdAt: number;
  updatedAt: number;
  version: number;
  capabilities: string[];
  useSound?: string;
  emitSound?: string;
  soundPlayback?: import('zod').infer<typeof import('../network/protocol').itemSoundPlaybackSchema> | null;
  soundPlaybackReceivedAt?: number;
  params: Record<string, unknown>;
  carrierId?: string | null;
  display?: Record<string, string>;
  elevatorTravelZ?: number;
  elevatorAcousticPhase?: { id: number; state: 'opening' | 'arriving' | 'closing'; elapsedMs: number; durationMs: number };
  editorFields?: Array<{ id: string; value: string | number | boolean; displayValue?: string }> | null;
  inspectFields?: Array<{ id: string; displayValue: string }> | null;
  pianoPitchMap?: number[] | null;
  elevatorControls?: { title: string; autoOpen: boolean; options: Array<{ id: string; label: string; tooltip?: string }> } | null;
  occupiedOffsets: Array<{ x: number; y: number }>;
};

/** Server-owned inclusive rectangle carrying a looping world sound. */
export type AmbianceRegion = {
  effects?: import('../audio/effects').EffectStage[];
  id: string;
  name: string;
  soundId: string;
  floorZ: number;
  startX: number;
  startY: number;
  endX: number;
  endY: number;
  volume: number;
  fadeDistance: number;
  sortKey?: string;
  listEntry?: import('./builderCatalog').BuilderListEntry | null;
};

export type NamedRegion = {
  id: string;
  name: string;
  floorZ: number;
  startX: number;
  startY: number;
  endX: number;
  endY: number;
  effects?: import('../audio/effects').EffectStage[];
  environmentPriority?: number;
  editor?: BuilderProjection;
  sortKey?: string;
  listEntry?: import('./builderCatalog').BuilderListEntry | null;
};

/** Ordered endpoints of a one-square-wide moving sidewalk. */
export type Travelator = NamedRegion & { secondsPerSquare?: number };

/** A straight walkable flight between two platform elevations. */
export type Incline = import('zod').infer<typeof import('../network/protocol').inclineSchema>;

export type AmbianceType = { id: string; title: string; url: string };

export type WallDoor = import('zod').infer<typeof import('../network/protocol').doorSchema>;

export type WallStructure = {
  doors?: WallDoor[];
  doorActions?: import('./builderCatalog').BuilderListEntry[] | null;
  id: string;
  floorZ: number;
  startX: number;
  startY: number;
  orientation: 'horizontal' | 'vertical';
  length: number;
  title: string;
  movementBlocked: boolean;
  soundTransmission: number;
  occlusionLowpassHz: number;
  height: number;
  preset: string;
  contactSound: string;
  sortKey?: string;
  listEntry?: import('./builderCatalog').BuilderListEntry | null;
};

export type StructurePreset = Omit<WallStructure, 'id' | 'floorZ' | 'startX' | 'startY' | 'orientation' | 'length' | 'preset' | 'doors'> & {
  id: string;
};

export type SelectionContext = 'pickupDrop' | 'delete' | 'edit' | 'use' | 'secondaryUse' | 'inspect' | 'manage' | null;

export type PeerState = {
  id: string;
  userId?: string | null;
  nickname: string;
  x: number;
  y: number;
  z: number;
  facingDeg: number;
  acousticZoneId: string;
  ridingTravelatorId?: string | null;
};

export type GameState = {
  readonly ui: InterfaceState;
  selectedItemIds: string[];
  selectionContext: SelectionContext;
  selectedItemId: string | null;
  itemPropertyKeys: string[];
  editingPropertyKey: string | null;
  readonly player: PlayerState;
  readonly world: WorldState;
  readonly session: SessionState;
};

export function createInitialState(): GameState {
  return {
    ui: new InterfaceState(),
    selectedItemIds: [],
    selectionContext: null,
    selectedItemId: null,
    itemPropertyKeys: [],
    editingPropertyKey: null,
    player: new PlayerState(),
    world: new WorldState(),
    session: new SessionState(),
  };
}
