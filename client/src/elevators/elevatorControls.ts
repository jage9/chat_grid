import type { OptionSelectorRequest } from '../input/optionSelector';
import type { IncomingMessage, OutgoingMessage } from '../network/protocol';
import type { GameState } from '../state/gameState';

type ElevatorControlsDeps = {
  state: {
    world: Pick<GameState['world'], 'elevators'>;
    player: Pick<GameState['player'], 'elevatorId'>;
    ui: Pick<GameState['ui'], 'mode'>;
  };
  choose: (request: OptionSelectorRequest) => void;
  closeChoice: (request: OptionSelectorRequest) => boolean;
  refreshChoice: (active: OptionSelectorRequest, next: OptionSelectorRequest) => boolean;
  send: (packet: OutgoingMessage) => void;
  updateStatus: (message: string) => void;
};

/** Choose a stop in the car you ride through the shared option selector, from the grid's projected stop list. */
export function createElevatorControls(deps: ElevatorControlsDeps) {
  let activeChoice: OptionSelectorRequest | null = null;
  let selectedElevatorId: string | null = null;
  let activeContext = '';

  function reset(): void {
    if (activeChoice) deps.closeChoice(activeChoice);
    activeChoice = null;
    selectedElevatorId = null;
    activeContext = '';
  }

  function controls() {
    return deps.state.world.elevators.get(deps.state.player.elevatorId ?? '')?.live?.controls ?? null;
  }

  function buildChoice(): OptionSelectorRequest | null {
    const elevatorId = deps.state.player.elevatorId;
    const projected = controls();
    if (!elevatorId || !projected) return null;
    if (!projected.options.length) {
      deps.updateStatus('No other elevator stops.');
      return null;
    }
    return {
      title: projected.title,
      options: projected.options,
      onCancel: () => { reset(); deps.state.ui.mode = 'normal'; },
      onSelect: (stopId) => {
        reset();
        deps.state.ui.mode = 'normal';
        if (deps.state.player.elevatorId !== elevatorId) {
          deps.updateStatus('You are no longer in this elevator.');
          return;
        }
        if (!controls()?.options.some(option => option.id === stopId)) {
          deps.updateStatus('This elevator stop is no longer available.');
          return;
        }
        deps.send({ type: 'elevator_select_stop', elevatorId, stopId });
      },
    };
  }

  function open(): void {
    const choice = buildChoice();
    if (!choice) return;
    reset();
    selectedElevatorId = deps.state.player.elevatorId;
    activeChoice = choice;
    activeContext = JSON.stringify(controls());
    deps.choose(choice);
  }

  /** Follow the car's projection into an open list, closing it once you leave the car. */
  function reconcile(): void {
    if (selectedElevatorId && (deps.state.player.elevatorId !== selectedElevatorId || !deps.state.world.elevators.has(selectedElevatorId))) {
      reset();
      return;
    }
    if (!activeChoice) return;
    const context = JSON.stringify(controls());
    if (context === activeContext) return;
    const choice = buildChoice();
    if (!choice || !deps.refreshChoice(activeChoice, choice)) {
      reset();
      return;
    }
    activeChoice = choice;
    activeContext = context;
  }

  function handleStatus(message: Extract<IncomingMessage, { type: 'elevator_status' }>): void {
    reconcile();
    if (message.event === 'entered' && controls()?.autoOpen) open();
    // Enter in a shut car asks for the floor list again.
    else if (message.event === 'choose') open();
  }

  return { open, handleStatus, reconcile, reset };
}

export type ElevatorMessage = Extract<IncomingMessage, { type: 'elevator_status' | 'elevator_position' | 'elevator_passenger' | 'elevator_result' }>;

type ElevatorMessageDeps = {
  state: {
    world: Pick<GameState['world'], 'elevators' | 'upsert'>;
    player: Pick<GameState['player'], 'elevatorId' | 'occupyElevator'>;
  };
  controls: Pick<ReturnType<typeof createElevatorControls>, 'handleStatus'>;
  updateStatus: (message: string) => void;
  pushChatMessage: (message: string) => void;
  cancel: () => void;
  refreshAudio: () => Promise<void>;
};

/** Follow the car you ride, passenger notices and a moving car's height. */
export function createElevatorMessages(deps: ElevatorMessageDeps) {
  return async function handle(message: ElevatorMessage): Promise<void> {
    if (message.type === 'elevator_passenger') { deps.pushChatMessage(message.message); return; }
    if (message.type === 'elevator_result') {
      // Like an item's use result: successes stay in chat history, refusals sound the cancel cue.
      if (message.ok) { if (message.message) deps.pushChatMessage(message.message); return; }
      deps.updateStatus(message.message);
      deps.cancel();
      return;
    }
    if (message.type === 'elevator_position') {
      const elevator = deps.state.world.elevators.get(message.elevatorId);
      if (!elevator) return;
      const live = elevator.live ?? { state: 'moving' as const, doorOpen: false, requestedStopIds: [] };
      deps.state.world.upsert('elevators', { ...elevator, live: { ...live, travelX: message.x, travelY: message.y, travelZ: message.z } });
      return;
    }
    const previous = deps.state.player.elevatorId;
    const occupied = message.event === 'exited' ? null : message.elevatorId;
    deps.state.player.occupyElevator(occupied);
    if (message.message) deps.updateStatus(message.message);
    deps.controls.handleStatus(message);
    if (previous !== occupied) await deps.refreshAudio();
  };
}
