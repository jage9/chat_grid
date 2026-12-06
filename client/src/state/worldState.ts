import type { Platform } from './platformGeometry';
import type { AmbianceRegion, Incline, NamedRegion, Travelator, WallStructure, WorldItem } from './gameState';
import type { DoorActionTarget } from './doorActions';
import type { IncomingMessage } from '../network/protocol';

/** Server-owned world projections; interface selection and device preferences live elsewhere. */
export type WorldState = {
  items: Map<string, WorldItem>;
  structures: Map<string, WallStructure>;
  doorActions: DoorActionTarget[];
  platforms: Map<string, Platform>;
  ambiances: Map<string, AmbianceRegion>;
  regions: Map<string, NamedRegion>;
  travelators: Map<string, Travelator>;
  inclines: Map<string, Incline>;
};

export function createWorldState(): WorldState {
  return { items: new Map(), structures: new Map(), doorActions: [], platforms: new Map(),
    ambiances: new Map(), regions: new Map(), travelators: new Map(), inclines: new Map() };
}

/** Install one committed restore snapshot before notifying audio and rendering. */
export function replaceWorldState(state: WorldState,
  snapshot: Extract<IncomingMessage, { type: 'world_restored' }>, receivedAt = performance.now()): void {
  if (snapshot.platforms) state.platforms = new Map(snapshot.platforms.map(entity => [entity.id, entity]));
  state.items = new Map(snapshot.items.map(item => [item.id, { ...item, soundPlaybackReceivedAt: receivedAt }]));
  state.structures = new Map(snapshot.structures.map(entity => [entity.id, entity]));
  state.ambiances = new Map(snapshot.ambiances.map(entity => [entity.id, entity]));
  state.regions = new Map(snapshot.regions.map(entity => [entity.id, entity]));
  state.travelators = new Map((snapshot.travelators ?? []).map(entity => [entity.id, entity]));
  state.inclines = new Map((snapshot.inclines ?? []).map(entity => [entity.id, entity]));
}
