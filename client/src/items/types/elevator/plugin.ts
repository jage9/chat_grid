import { elevatorParkedHeight, elevatorServesFloor, nearestElevatorStop } from './geometry';
import type { ItemBehaviorPlugin } from '../runtimeShared';

/** Declare the shaft footprint and elevator property presentation. */
export const itemBehaviorPlugin: ItemBehaviorPlugin = {
  id: 'elevator',
  order: 20,
  geometry: { isOnFloor: elevatorServesFloor, nearestFloor: nearestElevatorStop },
  formatPropertyEcho(previous, item, field, value) {
    if (field !== 'floorZs') return value;
    const parked = elevatorParkedHeight(item);
    return parked !== undefined && parked !== elevatorParkedHeight(previous)
      ? `${value}. Car parked at height ${parked}.`
      : value;
  },
};
