import type { SelectionContext } from './itemSelection';
import { ItemSelection } from './itemSelection';
import { createMenuCursor } from '../input/menuCursor';
import { createOwnedInteraction } from '../input/ownedInteraction';
import { createPendingAnnouncement } from '../input/pendingAnnouncement';
import type { ConfirmationRequest } from '../input/confirmationController';
import type { IncomingMessage, OutgoingMessage } from '../network/protocol';
import type { WorldItem } from '../state/gameState';
import type { GameMode, InterfaceState } from '../state/interfaceState';
import type { ItemAction } from './itemActionRequests';

type ItemManagementAction = 'delete' | 'transfer' | 'hand' | 'duplicate' | 'rules' | 'variables' | 'contents';
type ItemManagementTargetAction = 'transfer' | 'hand';

export type ItemManagementOption = {
  action: ItemManagementAction;
  label: string;
  tooltip?: string;
};

type ItemManagementConfirmContext = {
  itemId: string;
  action: 'delete' | 'transfer';
  prompt: string;
  targetUserId?: string;
};

export type ItemTransferTarget = {
  userId: string;
  username: string;
  online: boolean;
};

type ItemTargetResponse =
  | Extract<IncomingMessage, { type: 'item_transfer_targets' }>
  | Extract<IncomingMessage, { type: 'item_hand_targets' }>;

type ItemControllerDeps = {
  onBeginProperties?: () => void;
  state: {
    ui: Pick<InterfaceState, 'mode'>;
    world: { items: ReadonlyMap<string, WorldItem>;
      peers: ReadonlyMap<string, unknown> };
    player: { id: string | null };
  };
  signalingSend: (message: OutgoingMessage) => void;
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
  openRules?: (item: WorldItem) => void;
  openVariables?: (item: WorldItem) => void;
  openContents: (item: WorldItem) => void;
  openConfirmation: (request: ConfirmationRequest) => void;
  closeConfirmation: (request: ConfirmationRequest) => boolean;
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
  getManagementOptions: (item: WorldItem) => ItemManagementOption[];
  runManagementAction: (itemId: string, action: ItemManagementAction) => void;
  handleItemTransferTargets: (message: Extract<IncomingMessage, { type: 'item_transfer_targets' }>) => void;
  handleItemHandTargets: (message: Extract<IncomingMessage, { type: 'item_hand_targets' }>) => void;
  handleSelectItemModeInput: (code: string, key: string) => void;
  handleItemManageOptionsModeInput: (code: string, key: string) => void;
  handleItemManageTransferUserModeInput: (code: string, key: string) => void;
} {
  let itemManagementSelectedItemId: string | null = null;
  let itemManagementOptions: ItemManagementOption[] = [];
  const managementNavigation = createMenuCursor(), targetNavigation = createMenuCursor(), selectionNavigation = createMenuCursor();
  const selection = new ItemSelection();
  const ownership = createOwnedInteraction();
  let itemManagementTransferTargets: ItemTransferTarget[] = [];
  let itemManagementTargetAction: ItemManagementTargetAction | null = null;
  let itemManagementReturnMode: GameMode | null = null;
  let itemPropertiesShowAll = false;
  const loadingTargets = createPendingAnnouncement(deps.updateStatus);

  const managementRows = () => itemManagementOptions.map(option => ({ ...option, id: option.action }));
  const targetRows = () => itemManagementTransferTargets.map(target => ({ ...target, id: target.userId, label: transferTargetLabel(target) }));
  const selectionRows = () => selection.selectedItemIds.flatMap(id => {
    const item = deps.state.world.items.get(id);
    return item ? [{ id, label: selection.selectionContext ? selectionItemLabel(item, selection.selectionContext) : deps.itemLabel(item) }] : [];
  });
  function getManagementOptions(item: WorldItem): ItemManagementOption[] {
    return deps.getActions(item.id)
      .filter((action): action is ItemAction & { id: ItemManagementAction } =>
        ['rules', 'variables', 'contents', 'delete', 'transfer', 'hand', 'duplicate'].includes(action.id))
      .map(({ id, label, tooltip }) => ({ action: id, label, tooltip }));
  }

  function transferTargetLabel(target: ItemTransferTarget): string {
    return target.online ? `${target.username}, online` : `${target.username}, offline`;
  }

  function resetItemManagementState(): void {
    ownership.reset();
    itemManagementSelectedItemId = null;
    itemManagementOptions = [];
    managementNavigation.reset();
    itemManagementReturnMode = null;
    resetItemManagementTargetSelection();
  }

  function resetItemManagementTargetSelection(): void {
    loadingTargets.cancel();
    itemManagementTransferTargets = [];
    targetNavigation.reset();
    itemManagementTargetAction = null;
  }

  function getManagementActionItem(itemId: string, action: ItemManagementAction): WorldItem | undefined {
    const item = deps.state.world.items.get(itemId);
    if (item && getManagementOptions(item).some((option) => option.action === action)) return item;
    deps.updateStatus(item ? 'This item action is no longer available.' : 'Item no longer exists.');
    deps.sfxUiCancel();
    return undefined;
  }

  function closeItemManagement(returnMode: GameMode = 'normal'): void {
    deps.state.ui.mode = returnMode;
    resetItemManagementState();
  }

  function returnFromManagementAction(message?: string): void {
    if (itemManagementReturnMode !== null) {
      closeItemManagement(itemManagementReturnMode);
    } else {
      resetItemManagementTargetSelection();
      deps.state.ui.mode = 'itemManageOptions';
    }
    deps.updateStatus(message ?? managementRows()[managementNavigation.index]?.label ?? 'Cancelled.');
  }

  function openItemManagementConfirm(context: ItemManagementConfirmContext): void {
    ownership.delegate<void>({ active: () => itemManagementSelectedItemId === context.itemId,
      open: (onConfirm, onCancel) => {
        const request = { prompt: context.prompt, onConfirm, onCancel };
        deps.openConfirmation(request); return () => { deps.closeConfirmation(request); };
      }, select: () => {
        const item = getManagementActionItem(context.itemId, context.action);
        closeItemManagement(item ? 'normal' : itemManagementReturnMode ?? 'normal');
        if (!item) return;
        if (context.action === 'delete') deps.signalingSend({ type: 'item_delete', itemId: context.itemId });
        else if (context.targetUserId) deps.signalingSend({ type: 'item_transfer', itemId: context.itemId, targetUserId: context.targetUserId });
      }, cancel: () => returnFromManagementAction() });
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
    deps.requestActions(item.id, () => { if (generation === ownership.generation) openItemManagement(item); });
  }

  function openItemManagement(item: WorldItem): void {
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

  function startManagementAction(item: WorldItem, action: ItemManagementAction): void {
    resetItemManagementTargetSelection();
    if (action === 'contents') {
      closeItemManagement();
      deps.openContents(item);
      return;
    }
    if (action === 'rules' || action === 'variables') {
      closeItemManagement();
      (action === 'rules' ? deps.openRules : deps.openVariables)?.(item);
      return;
    }
    if (action === 'duplicate') {
      closeItemManagement();
      deps.signalingSend({ type: 'item_duplicate', itemId: item.id });
      return;
    }
    if (action === 'delete') {
      openItemManagementConfirm({ itemId: item.id, action, prompt: `Delete ${deps.itemLabel(item)}?` });
      return;
    }
    itemManagementTargetAction = action;
    deps.state.ui.mode = 'itemManageOptions';
    deps.signalingSend(action === 'hand'
      ? { type: 'item_hand_targets', itemId: item.id }
      : { type: 'item_transfer_targets', itemId: item.id });
    loadingTargets.start('Loading users...', () => deps.state.ui.mode === 'itemManageOptions'
      && itemManagementSelectedItemId === item.id && itemManagementTargetAction === action);
    deps.sfxUiBlip();
  }

  function runManagementAction(itemId: string, action: ItemManagementAction): void {
    resetItemManagementState();
    const generation = ownership.generation;
    deps.requestActions(itemId, () => { if (generation === ownership.generation) runCurrentManagementAction(itemId, action); });
  }

  function runCurrentManagementAction(itemId: string, action: ItemManagementAction): void {
    const item = getManagementActionItem(itemId, action);
    if (!item) return;
    resetItemManagementState();
    itemManagementReturnMode = deps.state.ui.mode;
    itemManagementSelectedItemId = item.id;
    startManagementAction(item, action);
  }

  function beginItemProperties(item: WorldItem, showAll = false): void {
    resetItemManagementState();
    if (showAll) { openItemProperties(item, true); return; }
    const generation = ownership.generation;
    deps.requestActions(item.id, () => {
      if (generation !== ownership.generation) return;
      if (!deps.getActions(item.id).some((action) => action.id === 'edit')) {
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
      if (selection.selectedItemId !== itemId || deps.getActions(itemId).some(row => row.id === action)) return;
      deps.onBeginProperties?.();
      selection.clearProperties();
      deps.state.ui.mode = 'normal';
      deps.updateStatus('This item action is no longer available.');
      deps.sfxUiCancel();
    });
  }

  function handleItemTargets(action: ItemManagementTargetAction, message: ItemTargetResponse): void {
    if (
      deps.state.ui.mode !== 'itemManageOptions' ||
      itemManagementSelectedItemId !== message.itemId ||
      itemManagementTargetAction !== action
    ) {
      return;
    }
    loadingTargets.cancel();
    if (!getManagementActionItem(message.itemId, action)) {
      closeItemManagement(itemManagementReturnMode ?? 'normal');
      return;
    }
    itemManagementTransferTargets = [...message.targets];
    if (itemManagementTransferTargets.length === 0) {
      returnFromManagementAction(action === 'hand' ? 'No nearby users available to hand item to.' : 'No users available to transfer ownership to.');
      deps.sfxUiCancel();
      return;
    }
    targetNavigation.open(targetRows());
    deps.state.ui.mode = 'itemManageTransferUser';
    deps.announceMenuEntry('Users', transferTargetLabel(itemManagementTransferTargets[0]));
  }

  function handleItemTransferTargets(message: Extract<IncomingMessage, { type: 'item_transfer_targets' }>): void {
    handleItemTargets('transfer', message);
  }

  function handleItemHandTargets(message: Extract<IncomingMessage, { type: 'item_hand_targets' }>): void {
    handleItemTargets('hand', message);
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
      if (context === 'pickupDrop') {
        deps.pickupDropItem(selected);
        return;
      }
      if (context === 'delete') {
        deps.signalingSend({ type: 'item_delete', itemId: selected.id });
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
    if (itemManagementReturnMode !== null) {
      if (code === 'Escape') {
        returnFromManagementAction();
        deps.sfxUiCancel();
      }
      return;
    }
    if (!itemManagementSelectedItemId) {
      deps.state.ui.mode = 'normal';
      resetItemManagementState();
      return;
    }
    const item = deps.state.world.items.get(itemManagementSelectedItemId);
    if (!item) {
      deps.state.ui.mode = 'normal';
      resetItemManagementState();
      deps.updateStatus('Item no longer exists.');
      deps.sfxUiCancel();
      return;
    }
    const previousAction = managementNavigation.selectedId;
    itemManagementOptions = getManagementOptions(item);
    if (!itemManagementOptions.length) { closeItemManagement(); deps.updateStatus('No item management actions available.'); deps.sfxUiCancel(); return; }
    const rows = managementRows(); managementNavigation.reconcile(rows);
    if (code === 'Enter' && previousAction && !rows.some(row => row.id === previousAction)) {
      deps.updateStatus(`This item action is no longer available. ${managementRows()[managementNavigation.index].label}.`);
      deps.sfxUiCancel();
      return;
    }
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
      const action = managementRows()[managementNavigation.index].action;
      const generation = ownership.generation;
      deps.requestActions(item.id, () => {
        if (generation !== ownership.generation) return;
        const current = getManagementActionItem(item.id, action);
        if (current) startManagementAction(current, action);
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

  function handleItemManageTransferUserModeInput(code: string, key: string): void {
    if (
      deps.state.ui.mode !== 'itemManageTransferUser' ||
      !itemManagementSelectedItemId ||
      !itemManagementTargetAction ||
      itemManagementTransferTargets.length === 0
    ) {
      returnFromManagementAction();
      return;
    }
    const rows = targetRows();
    const control = targetNavigation.handle(code, key, rows, { label: row => row.label, tooltip: () => undefined, updateStatus: deps.updateStatus, blip: deps.sfxUiBlip });
    if (control.type === 'move') return;
    if (control.type === 'select') {
      const item = getManagementActionItem(itemManagementSelectedItemId, itemManagementTargetAction);
      const target = itemManagementTransferTargets[targetNavigation.index];
      if (!item || !target) {
        closeItemManagement(itemManagementReturnMode ?? 'normal');
        return;
      }
      const targetAction = itemManagementTargetAction;
      if (targetAction === 'hand') {
        deps.state.ui.mode = 'normal';
        deps.signalingSend({
          type: 'item_hand',
          itemId: item.id,
          targetUserId: target.userId,
        });
        resetItemManagementState();
        return;
      }
      resetItemManagementTargetSelection();
      openItemManagementConfirm({
        itemId: item.id,
        action: 'transfer',
        prompt: `Transfer ${deps.itemLabel(item)} to ${target.username}?`,
        targetUserId: target.userId,
      });
      return;
    }
    if (control.type === 'cancel') {
      returnFromManagementAction();
      deps.sfxUiCancel();
    }
  }

  return {
    selection,
    reset: () => { selection.reset(); ownership.reset(); selectionNavigation.reset(); resetItemManagementState(); },
    beginItemSelection,
    beginItemManagement,
    beginItemProperties,
    recomputeActiveItemPropertyKeys,
    reconcileAccess,
    getManagementOptions,
    runManagementAction,
    handleItemTransferTargets,
    handleItemHandTargets,
    handleSelectItemModeInput,
    handleItemManageOptionsModeInput,
    handleItemManageTransferUserModeInput,
  };
}
