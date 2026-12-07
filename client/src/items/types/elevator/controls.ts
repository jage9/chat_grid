import type { OptionSelectorRequest } from '../../../input/optionSelector';
import type { IncomingMessage, OutgoingMessage } from '../../../network/protocol';
import type { GameState } from '../../../state/gameState';

type ElevatorControlsDeps = {
  state: {
    world: Pick<GameState['world'], 'items'>;
    player: Pick<GameState['player'], 'elevatorItemId'>;
    ui: Pick<GameState['ui'], 'mode'>;
  };
  choose: (request: OptionSelectorRequest) => void;
  closeChoice: (request: OptionSelectorRequest) => boolean;
  refreshChoice: (active: OptionSelectorRequest, next: OptionSelectorRequest) => boolean;
  send: (packet: OutgoingMessage) => void;
  updateStatus: (message: string) => void;
};

/** Use the common option selector for destinations in the occupied elevator. */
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

  function choiceContext(): string {
    const item = deps.state.world.items.get(deps.state.player.elevatorItemId ?? '');
    if (!item) return '';
    return JSON.stringify(item.elevatorControls);
  }

  function buildChoice(): OptionSelectorRequest | null {
    const itemId = deps.state.player.elevatorItemId;
    const item = itemId ? deps.state.world.items.get(itemId) : undefined;
    if (!item || item.type !== 'elevator') return null;
    const controls = item.elevatorControls;
    const options = controls?.options ?? [];
    if (!options.length) {
      deps.updateStatus('No other elevator stops.');
      return null;
    }
    return {
      title: controls!.title,
      options,
      onCancel: () => { reset(); deps.state.ui.mode = 'normal'; },
      onSelect: (value) => {
        reset();
        deps.state.ui.mode = 'normal';
        if (deps.state.player.elevatorItemId !== item.id) {
          deps.updateStatus('You are no longer in this elevator.');
          return;
        }
        const offered = deps.state.world.items.get(item.id)?.elevatorControls?.options;
        if (!offered?.some(option => option.id === value)) {
          deps.updateStatus('This elevator stop is no longer available.');
          return;
        }
        deps.send({ type: 'elevator_select_floor', itemId: item.id, z: Number(value) });
      },
    };
  }

  function open(): void {
    const choice = buildChoice();
    if (!choice) return;
    reset();
    selectedElevatorId = deps.state.player.elevatorItemId;
    activeChoice = choice;
    activeContext = choiceContext();
    deps.choose(choice);
  }

  function reconcile(): void {
    if (selectedElevatorId && (deps.state.player.elevatorItemId !== selectedElevatorId || !deps.state.world.items.has(selectedElevatorId))) {
      reset();
      return;
    }
    if (!activeChoice) return;
    const context = choiceContext();
    if (context === activeContext) return;
    const choice = buildChoice();
    if (!choice || !deps.refreshChoice(activeChoice, choice)) {
      reset();
      return;
    }
    activeChoice = choice;
    activeContext = context;
  }

  function handleStatus(message: Extract<IncomingMessage, { type: 'item_elevator_status' }>): void {
    reconcile();
    const item = deps.state.world.items.get(message.itemId);
    if (message.event === 'entered' && item?.elevatorControls?.autoOpen) open();
  }

  return { open, handleStatus, reconcile, reset };
}
