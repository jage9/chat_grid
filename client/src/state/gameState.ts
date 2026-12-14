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
  /** Units in a stack of identical items; absent or 1 for an ordinary item. */
  quantity?: number;
  display?: Record<string, string>;
  /** `metadata` describes a field the item type does not define, such as a rule variable. */
  editorFields?: Array<{ id: string; value: string | number | boolean; displayValue?: string; metadata?: Record<string, unknown> }> | null;
  inspectFields?: Array<{ id: string; displayValue: string }> | null;
  pianoPitchMap?: number[] | null;
  occupiedOffsets: Array<{ x: number; y: number }>;
};

/** Server-owned inclusive volume carrying one looping world sound. */
export type AmbianceRegion = {
  soundPlayback?: WorldItem['soundPlayback'];
  soundPlaybackReceivedAt?: number;
  effects?: import('../audio/effects').EffectStage[];
  id: string;
  name: string;
  soundId: string;
  startZ: number;
  endZ: number;
  startX: number;
  startY: number;
  endX: number;
  endY: number;
  volume: number;
  fadeDistance: number;
  listEntry?: import('./builderCatalog').BuilderListEntry | null;
};

export type NamedRegion = {
  id: string;
  name: string;
  startZ: number;
  endZ: number;
  startX: number;
  startY: number;
  endX: number;
  endY: number;
  effects?: import('../audio/effects').EffectStage[];
  environmentPriority?: number;
  editor?: BuilderProjection;
  listEntry?: import('./builderCatalog').BuilderListEntry | null;
};

/** A named audio channel: its name, volume and region output. */
export type AudioChannel = import('zod').infer<typeof import('../network/domains/spaces').audioChannelSchema>;

/** Ordered endpoints of a one-square-wide moving sidewalk. */
export type Travelator = Omit<NamedRegion, 'startZ' | 'endZ'> & { floorZ: number; secondsPerSquare?: number };

/** A straight walkable flight between two platform elevations. */
export type Incline = import('zod').infer<typeof import('../network/protocol').inclineSchema>;

/** A World Builder car with ordered stops and its current state. */
export type Elevator = import('zod').infer<typeof import('../network/protocol').elevatorSchema> & { soundPlaybackReceivedAt?: number };

export type AmbianceType = { id: string; title: string; url: string };

export type WallDoor = import('zod').infer<typeof import('../network/protocol').doorSchema>;

export type WallStructure = {
  doors?: WallDoor[];
  doorActions?: import('./builderCatalog').BuilderListEntry[] | null;
  id: string;
  startZ: number;
  endZ: number;
  startX: number;
  startY: number;
  orientation: 'horizontal' | 'vertical';
  length: number;
  title: string;
  movementBlocked: boolean;
  soundTransmission: number;
  occlusionLowpassHz: number;
  preset: string;
  contactSound: string;
  listEntry?: import('./builderCatalog').BuilderListEntry | null;
};

export type StructurePreset = Omit<WallStructure, 'id' | 'startZ' | 'endZ' | 'startX' | 'startY' | 'orientation' | 'length' | 'preset' | 'doors'> & {
  id: string;
};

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
  readonly player: PlayerState;
  readonly world: WorldState;
  readonly session: SessionState;
};

export function createInitialState(): GameState {
  return {
    ui: new InterfaceState(),
    player: new PlayerState(),
    world: new WorldState(),
    session: new SessionState(),
  };
}
