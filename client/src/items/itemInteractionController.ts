import type { SelectionContext } from './itemSelection';
import { ItemSelection } from './itemSelection';
import { createMenuCursor } from '../input/menuCursor';
import { createOwnedInteraction } from '../input/ownedInteraction';
import type { WorldItem } from '../state/gameState';
import type { InterfaceState } from '../state/interfaceState';
import type { ItemAction } from './itemActionRequests';

type ItemControllerDeps = {
  onBeginProperties?: () => void;
  state: {
    ui: Pick<InterfaceState, 'mode'>;
    world: { items: ReadonlyMap<string, WorldItem>;
      peers: ReadonlyMap<string, unknown> };
    player: { id: string | null };
  };
  announceMenuEntry: (title: string, firstOption: string) => void;
  updateStatus: (message: string) => void;
  sfxUiBlip: () => void;
  sfxUiCancel: () => void;
  getActions: (itemId: string) => ItemAction[];
  requestActions: (itemId: string, apply: () => void) => void;
  itemLabel: (item: WorldItem) => string;
  getEditableItemPropertyKeys: (item: WorldItem) => string[];
  getInspectItemPropertyKeys: (item: WorldItem) => string[];
  getItemPropertyValue: (item: WorldItem, key: string) => string;
  itemPropertyLabel: (item: WorldItem | undefined, key: string) => string;
  useItem: (item: WorldItem) => void;
  secondaryUseItem: (item: WorldItem) => void;
  pickupDropItem: (item: WorldItem) => void;
  dispatchAction: (itemId: string, action: ItemAction, onCancel?: () => void) => void;
};

/**
 * Creates the shared item selection/management/property flow controller.
 */
export function createItemInteractionController(deps: ItemControllerDeps): {
  selection: ItemSelection;
  reset: () => void;
  beginItemSelection: (context: Exclude<SelectionContext, null>, items: WorldItem[]) => void;
  beginItemManagement: (item: WorldItem) => void;
  beginItemProperties: (item: WorldItem, showAll?: boolean) => void;
  recomputeActiveItemPropertyKeys: (itemId: string) => void;
  reconcileAccess: () => void;
  getManagementOptions: (item: WorldItem) => ItemAction[];
  handleSelectItemModeInput: (code: string, key: string) => void;
  handleItemManageOptionsModeInput: (code: string, key: string) => void;
} {
  let itemManagementSelectedItemId: string | null = null;
  let itemManagementOptions: ItemAction[] = [];
  const managementNavigation = createMenuCursor(), selectionNavigation = createMenuCursor();
  const selection = new ItemSelection();
  const ownership = createOwnedInteraction();
  let itemPropertiesShowAll = false;

  const managementRows = () => itemManagementOptions;
  const selectionRows = () => selection.selectedItemIds.flatMap(id => {
    const item = deps.state.world.items.get(id);
    return item ? [{ id, label: selection.selectionContext ? selectionItemLabel(item, selection.selectionContext) : deps.itemLabel(item) }] : [];
  });
  function getManagementOptions(item: WorldItem): ItemAction[] {
    return deps.getActions(item.id).filter(action => action.management);
  }

  function resetItemManagementState(): void {
    ownership.reset();
    itemManagementSelectedItemId = null;
    itemManagementOptions = [];
    managementNavigation.reset();
  }

  function selectionItemLabel(item: WorldItem, context: Exclude<SelectionContext, null>): string {
    const baseLabel = deps.itemLabel(item);
    const carriedByPlayer = deps.state.player.id !== null && item.carrierId === deps.state.player.id;
    const label = carriedByPlayer ? `${baseLabel}, held` : baseLabel;
    if (context === 'pickupDrop') {
      return `${carriedByPlayer ? 'Drop' : 'Pick up'} ${label}`;
    }
    return label;
  }

  function beginItemSelection(context: Exclude<SelectionContext, null>, items: WorldItem[]): void {
    resetItemManagementState();
    if (items.length === 0) {
      deps.updateStatus('No items available.');
      deps.sfxUiCancel();
      return;
    }
    deps.state.ui.mode = 'selectItem';
    selection.selectCandidates(context, items.map(item => item.id));
    selectionNavigation.open(selectionRows());
    deps.announceMenuEntry('Select item', selectionItemLabel(items[0], context));
  }

  function beginItemManagement(item: WorldItem): void {
    resetItemManagementState();
    const generation = ownership.generation;
    deps.requestActions(item.id, () => {
      if (generation !== ownership.generation) return;
      const current = deps.state.world.items.get(item.id);
      if (!current) {
        deps.updateStatus('Item no longer exists.');
        deps.sfxUiCancel();
        return;
      }
      openItemManagement(current);
    });
  }

  function openItemManagement(item: WorldItem): void {
    if (item.carrierId) {
      deps.updateStatus('Manage held items from Inventory.');
      deps.sfxUiCancel();
      return;
    }
    const options = getManagementOptions(item);
    if (options.length === 0) {
      deps.updateStatus('No item management actions available.');
      deps.sfxUiCancel();
      return;
    }
    resetItemManagementState();
    itemManagementSelectedItemId = item.id;
    itemManagementOptions = options;
    managementNavigation.open(managementRows());
    deps.state.ui.mode = 'itemManageOptions';
    deps.announceMenuEntry('Items', itemManagementOptions[0].label);
  }

  function beginItemProperties(item: WorldItem, showAll = false): void {
    resetItemManagementState();
    if (showAll) { openItemProperties(item, true); return; }
    const generation = ownership.generation;
    deps.requestActions(item.id, () => {
      if (generation !== ownership.generation) return;
      if (!deps.getActions(item.id).some(action => action.executor?.kind === 'client' && action.executor.adapter === 'edit')) {
        deps.updateStatus('This item action is no longer available.');
        deps.sfxUiCancel();
        return;
      }
      openItemProperties(item, false);
    });
  }

  function openItemProperties(item: WorldItem, showAll: boolean): void {
    deps.onBeginProperties?.();
    itemPropertiesShowAll = showAll;
    selection.openProperties(item.id, showAll ? deps.getInspectItemPropertyKeys(item) : deps.getEditableItemPropertyKeys(item));
    deps.state.ui.mode = 'itemProperties';
    if (selection.itemPropertyKeys.length === 0) {
      deps.updateStatus('No properties available.');
      deps.sfxUiCancel();
      deps.state.ui.mode = 'normal';
      selection.clearProperties();
      return;
    }
    const key = selection.itemPropertyKeys[0];
    const value = deps.getItemPropertyValue(item, key);
    deps.updateStatus(`${deps.itemPropertyLabel(item, key)}: ${value}`);
    deps.sfxUiBlip();
  }

  function recomputeActiveItemPropertyKeys(itemId: string): void {
    if (selection.selectedItemId !== itemId) {
      return;
    }
    const item = deps.state.world.items.get(itemId);
    if (!item) {
      return;
    }
    const nextKeys = itemPropertiesShowAll ? deps.getInspectItemPropertyKeys(item) : deps.getEditableItemPropertyKeys(item);
    selection.setPropertyKeys(nextKeys);
  }

  function reconcileAccess(): void {
    const itemId = selection.selectedItemId;
    if (!itemId || !['itemProperties', 'itemPropertyEdit', 'optionSelect', 'coordinateEditor', 'coordinateAxisEdit'].includes(deps.state.ui.mode)) return;
    const action = itemPropertiesShowAll ? 'inspect' : 'edit';
    deps.requestActions(itemId, () => {
      if (selection.selectedItemId !== itemId || deps.getActions(itemId).some(row => row.executor?.kind === 'client' && row.executor.adapter === action)) return;
      deps.onBeginProperties?.();
      selection.clearProperties();
      deps.state.ui.mode = 'normal';
      deps.updateStatus('This item action is no longer available.');
      deps.sfxUiCancel();
    });
  }

  function handleSelectItemModeInput(code: string, key: string): void {
    if (selection.selectedItemIds.length === 0) {
      deps.state.ui.mode = 'normal';
      selection.clearCandidates();
      return;
    }
    const previous = selectionNavigation.selectedId, rows = selectionRows();
    selectionNavigation.reconcile(rows);
    if (code === 'Enter' && previous && !rows.some(row => row.id === previous)) { deps.updateStatus('Item no longer exists.'); deps.sfxUiCancel(); return; }
    const control = selectionNavigation.handle(code, key, rows, { label: row => row.label, searchLabel: row => {
      const item = deps.state.world.items.get(row.id); return item ? deps.itemLabel(item) : '';
    }, tooltip: () => undefined, updateStatus: deps.updateStatus, blip: deps.sfxUiBlip });
    if (control.type === 'move') return;
    if (control.type === 'select') {
      const selected = deps.state.world.items.get(selectionNavigation.selectedId ?? '');
      if (!selected) {
        deps.state.ui.mode = 'normal';
        selection.clearCandidates();
        return;
      }
      const context = selection.selectionContext;
      deps.state.ui.mode = 'normal';
      selection.clearCandidates();
      if (selected.carrierId && (context === 'manage' || context === 'edit' || context === 'inspect')) {
        deps.updateStatus('Manage held items from Inventory.');
        deps.sfxUiCancel();
        return;
      }
      if (context === 'pickupDrop') {
        deps.pickupDropItem(selected);
        return;
      }
      if (context === 'edit') {
        beginItemProperties(selected);
        return;
      }
      if (context === 'use') {
        deps.useItem(selected);
        return;
      }
      if (context === 'secondaryUse') {
        deps.secondaryUseItem(selected);
        return;
      }
      if (context === 'inspect') {
        beginItemProperties(selected, true);
        return;
      }
      if (context === 'manage') {
        beginItemManagement(selected);
      }
      return;
    }
    if (control.type === 'cancel') {
      deps.state.ui.mode = 'normal';
      selection.clearCandidates();
      deps.updateStatus('Cancelled.');
      deps.sfxUiCancel();
    }
  }

  function handleItemManageOptionsModeInput(code: string, key: string): void {
    if (deps.state.ui.mode !== 'itemManageOptions') return;
    if (!itemManagementSelectedItemId) {
      deps.state.ui.mode = 'normal';
      resetItemManagementState();
      return;
    }
    const item = deps.state.world.items.get(itemManagementSelectedItemId);
    if (!item || item.carrierId) {
      deps.state.ui.mode = 'normal';
      resetItemManagementState();
      deps.updateStatus(item ? 'Manage held items from Inventory.' : 'Item no longer exists.');
      deps.sfxUiCancel();
      return;
    }
    const rows = managementRows();
    const control = managementNavigation.handle(code, key, rows, {
      label: (entry) => entry.label,
      tooltip: (entry) => entry.tooltip,
      updateStatus: deps.updateStatus,
      blip: deps.sfxUiBlip,
      helpBlip: deps.sfxUiBlip,
    });
    if (control.type === 'move') {
      return;
    }
    if (code === 'Space') return;
    if (control.type === 'select') {
      const action = rows[managementNavigation.index];
      resetItemManagementState();
      deps.state.ui.mode = 'normal';
      const generation = ownership.generation;
      deps.dispatchAction(item.id, action, () => {
        if (generation !== ownership.generation) return;
        const current = deps.state.world.items.get(item.id);
        if (current) beginItemManagement(current);
      });
      return;
    }
    if (control.type === 'cancel') {
      deps.state.ui.mode = 'normal';
      resetItemManagementState();
      deps.updateStatus('Cancelled.');
      deps.sfxUiCancel();
    }
  }

  return {
    selection,
    reset: () => { selection.reset(); selectionNavigation.reset(); resetItemManagementState(); },
    beginItemSelection,
    beginItemManagement,
    beginItemProperties,
    recomputeActiveItemPropertyKeys,
    reconcileAccess,
    getManagementOptions,
    handleSelectItemModeInput,
    handleItemManageOptionsModeInput,
  };
}
