import type { WorldItem } from '../state/gameState';
import type { DoorActionTarget } from '../state/doorActions';
import type { OptionSelectorRequest } from '../input/optionSelector';
import type { createItemActionRequests, ItemSelectionPurpose } from './itemActionRequests';

/** Render one command's targets exactly as projected by the grid. */
export function createItemSelection(deps: {
  requests: ReturnType<typeof createItemActionRequests>;
  item: (id: string) => WorldItem | undefined;
  choose: (request: OptionSelectorRequest) => void;
  useDoor: (door: DoorActionTarget, secondary: boolean) => void;
  normal: () => void;
  status: (text: string) => void;
  cancelCue: () => void;
}) {
  return {
    select(purpose: ItemSelectionPurpose, perform: (item: WorldItem) => void) {
      deps.requests.request(undefined, false, () => {
        const selection = deps.requests.selection();
        if (!selection) return;
        const choose = (id: string) => {
          deps.normal();
          const target = selection.targets.find(target => target.id === id);
          if (target?.kind === 'door') deps.useDoor(target.door, purpose === 'secondaryUse');
          else if (target?.kind === 'item') {
            const item = deps.item(target.itemId);
            if (item) perform(item);
          }
        };
        if (!selection.targets.length) {
          deps.status(selection.emptyMessage);
          deps.cancelCue();
        } else if (selection.defaultTargetId) choose(selection.defaultTargetId);
        else if (selection.targets.length === 1) choose(selection.targets[0].id);
        else deps.choose({ title: selection.title, options: selection.targets,
          onCancel: deps.normal, onSelect: choose });
      }, purpose);
    },
  };
}
