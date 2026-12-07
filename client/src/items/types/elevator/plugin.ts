import { elevatorParkedHeight, elevatorServesFloor, nearestElevatorStop } from './geometry';
import { itemAudioId } from '../../../audio/worldAudioIdentity';
import { getItemSpatialConfig } from '../itemAudio';
import type { ItemBehaviorPlugin } from '../runtimeShared';
import { createElevatorControls } from './controls';
import { ElevatorAudioRuntime } from './runtime';

/** Declare the shaft footprint and elevator property presentation. */
export const itemBehaviorPlugin: ItemBehaviorPlugin = {
  id: 'elevator',
  order: 20,
  packets: ['elevator_position', 'elevator_passenger', 'item_elevator_status'],
  commands: ['chooseElevatorFloor'],
  geometry: { isOnFloor: elevatorServesFloor, nearestFloor: nearestElevatorStop },
  create(deps) {
    const runtime = new ElevatorAudioRuntime(deps.audio, deps.resolveSoundUrl, getItemSpatialConfig,
      () => deps.state.player.elevatorItemId, (item) => deps.itemAcousticMix(itemAudioId(item.id, 'cabin')));
    const controls = createElevatorControls({
      state: deps.state,
      choose: (request) => deps.choices.open(request),
      closeChoice: (request) => deps.choices.close(request),
      refreshChoice: (active, next) => deps.choices.refresh(active, next),
      send: deps.signalingSend,
      updateStatus: deps.updateStatus,
    });
    return {
      audio: { layer: 'item', runtime },
      onCleanup: controls.reset,
      onWorldUpdate: controls.reconcile,
      runModeCommand(mode, id) {
        if (mode !== 'normal' || id !== 'chooseElevatorFloor') return false;
        controls.open();
        return true;
      },
      async onIncomingMessage(message) {
        if (message.type === 'elevator_position') {
          const item = deps.state.world.items.get(message.itemId);
          if (item?.type === 'elevator') {
            deps.updateWorldItem({ ...item, elevatorTravelZ: message.z });
            await deps.refreshItemAudio();
          }
          return true;
        }
        if (message.type === 'elevator_passenger') {
          deps.pushChatMessage(message.message);
          return true;
        }
        if (message.type !== 'item_elevator_status') return false;
        const previous = deps.state.player.elevatorItemId;
        const occupied = message.event === 'exited' ? null : message.itemId;
        deps.occupyElevator(occupied);
        if (message.message) deps.updateStatus(message.message);
        controls.handleStatus(message);
        if (previous !== occupied) await deps.refreshItemAudio();
        return true;
      },
    };
  },
  formatPropertyEcho(previous, item, field, value) {
    if (field !== 'floorZs') return value;
    const parked = elevatorParkedHeight(item);
    return parked !== undefined && parked !== elevatorParkedHeight(previous)
      ? `${value}. Car parked at height ${parked}.`
      : value;
  },
};
