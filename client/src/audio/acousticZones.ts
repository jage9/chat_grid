import { type WorldItem } from '../state/gameState';
import { resolveWorldItemSourcePosition } from './worldItemPosition';

/** Returns the acoustic zone occupied by a user standing on a floor. */
export function floorAcousticZoneId(z: number): string {
  return `floor:${z}`;
}

/** Returns the acoustic zone occupied by a passenger in an elevator cabin. */
export function elevatorAcousticZoneId(itemId: string): string {
  return `elevator:${itemId}`;
}

/** Locate a held sound in its carrier's acoustic zone and a placed sound at its nearest emitting height. */
export function worldItemAcousticZoneId(item: WorldItem, state: {
  player: { id: string | null; z: number; acousticZoneId: string };
  world: { peers: ReadonlyMap<string, { acousticZoneId: string }> };
}): string {
  if (item.carrierId) {
    const carrier = item.carrierId === state.player.id ? state.player : state.world.peers.get(item.carrierId);
    if (carrier) return carrier.acousticZoneId;
  }
  return floorAcousticZoneId(resolveWorldItemSourcePosition(item, state.player.z).z);
}
