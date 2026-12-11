import type { SelectionContext } from './itemSelection';
import type { ItemSelection } from './itemSelection';
import { describe, expect, it, vi } from 'vitest';
import type { WorldItem } from '../state/gameState';
import { InterfaceState, type GameMode } from '../state/interfaceState';
import { createItemInteractionController } from './itemInteractionController';
import { createItemPropertyEditor } from './itemPropertyEditor';
import type { ItemAction } from './itemActionRequests';

const PLAYER_ID = 'player-1';
const ITEM_TITLE = 'Test item (test)';

function item(id: string, carrierId: string | null = null, capabilities = ['carryable']): WorldItem {
  return {
    id,
    type: 'test-item',
    title: 'Test item',
    x: 1,
    y: 1,
    z: 0,
    createdBy: 'player-1',
    updatedBy: 'player-1',
    createdAt: 1,
    updatedAt: 1,
    version: 1,
    capabilities,
    params: { title: 'Test item' },
    carrierId,
    occupiedOffsets: [{ x: 0, y: 0 }],
  };
}

function createFixture() {
  const held = item('held', PLAYER_ID);
  const ground = item('ground');
  const items = new Map<string, WorldItem>([
    [held.id, held],
    [ground.id, ground],
  ]);
  const state = {
    ui: new InterfaceState(),
    get selection(): ItemSelection { return controller.selection; },
    world: { items, peers: new Map<string, unknown>() },
    player: { id: PLAYER_ID, x: 1, y: 1, z: 0 },
    elevatorId: null as string | null,
  };
  const projections = new Map<string, ItemAction[]>([
    ['ground', [
      { id: 'edit', label: 'Edit item', tooltip: '', executor: { kind: 'client', adapter: 'edit' } },
      { id: 'transfer', management: true, label: 'Transfer ownership', tooltip: '' },
      { id: 'delete', management: true, label: 'Delete item', tooltip: '' },
      { id: 'duplicate', management: true, label: 'Duplicate here', tooltip: 'Create an independent copy on your square. You own the copy.' },
    ]],
    ['held', [
      { id: 'edit', label: 'Edit item', tooltip: '', executor: { kind: 'client', adapter: 'edit' } },
      { id: 'transfer', management: true, label: 'Transfer ownership', tooltip: '' },
      { id: 'hand', management: true, label: 'Hand to user', tooltip: '' },
      { id: 'delete', management: true, label: 'Delete item', tooltip: '' },
      { id: 'duplicate', management: true, label: 'Duplicate here', tooltip: 'Create an independent copy on your square. You own the copy.' },
    ]],
  ]);
  const deps = {
    state,
    onBeginProperties: vi.fn(),
    signalingSend: vi.fn(),
    announceMenuEntry: vi.fn(),
    updateStatus: vi.fn(),
    sfxUiBlip: vi.fn(),
    sfxUiCancel: vi.fn(),
    getActions: (itemId: string) => projections.get(itemId) ?? [],
    requestActions: vi.fn((_itemId: string, apply: () => void) => apply()),
    itemLabel: vi.fn(() => ITEM_TITLE),
    getEditableItemPropertyKeys: vi.fn(() => ['title']),
    getInspectItemPropertyKeys: vi.fn(() => ['title']),
    getItemPropertyValue: vi.fn(() => 'Test item'),
    itemPropertyLabel: vi.fn((_item: unknown, key: string) => key),
    useItem: vi.fn(),
    secondaryUseItem: vi.fn(),
    pickupDropItem: vi.fn(),
    dispatchAction: vi.fn<(itemId: string, action: ItemAction, onCancel?: () => void) => void>(),
  };
  const controller = createItemInteractionController(deps);
  return { controller, deps, held, ground, projections };
}

describe('item interaction controller', () => {
  it('does not reopen management from an action request that completes after reset', () => {
    const t = createFixture(); let complete: (() => void) | undefined;
    t.deps.requestActions.mockImplementationOnce((_id, apply) => { complete = apply; });
    t.controller.beginItemManagement(t.ground); t.controller.reset(); complete!();
    expect(t.deps.state.ui.mode).toBe('normal'); expect(t.deps.announceMenuEntry).not.toHaveBeenCalled();
  });

  it('uses one property cursor across inspection refresh and editing after reorder and removal', () => {
    const t = createFixture(); let keys = ['title', 'other', 'third'];
    t.ground.params.other = 1; t.ground.params.third = 2;
    t.deps.getEditableItemPropertyKeys.mockImplementation(() => keys);
    const editor = createItemPropertyEditor({ selection: t.controller.selection, state: t.deps.state,
      signalingSend: t.deps.signalingSend, updateStatus: t.deps.updateStatus, sfxUiBlip: t.deps.sfxUiBlip, sfxUiCancel: t.deps.sfxUiCancel,
      itemPropertyLabel: (_item, key) => key, getItemPropertyValue: (item, key) => String(item.params[key]),
      isItemPropertyEditable: (_item, key) => keys.includes(key), getItemPropertyOptionValues: () => undefined,
      getItemPropertyMetadata: (_type, key) => key === 'title' ? { valueType: 'text', maxLength: 80 } : { valueType: 'number', range: { min: 0, max: 100, step: 1 } },
      describeItemPropertyHelp: () => '', openOptionSelector: vi.fn(), applyTextInputEdit: vi.fn(), setReplaceTextOnNextType: vi.fn() });
    t.deps.onBeginProperties.mockImplementation(editor.reset); t.controller.beginItemProperties(t.ground);
    editor.handleItemPropertiesModeInput('ArrowDown', 'ArrowDown');
    keys = ['third', 'title', 'other']; t.controller.recomputeActiveItemPropertyKeys(t.ground.id);
    expect(editor.selectedPropertyKey()).toBe('other');
    editor.handleItemPropertiesModeInput('ArrowRight', 'ArrowRight');
    expect(t.deps.signalingSend.mock.lastCall![0]).toMatchObject({ fieldEdit: { field: 'other', operation: 'next' } });
    keys = ['third', 'title']; t.controller.recomputeActiveItemPropertyKeys(t.ground.id);
    expect(editor.selectedPropertyKey()).toBe('title'); editor.handleItemPropertiesModeInput('Enter', 'Enter');
    expect(editor.getTextEntry()).toMatchObject({ label: 'title' });
  });
  it('rechecks an open editor against the latest action projection after a role change', () => {
    const { controller, deps, ground, projections } = createFixture();
    controller.beginItemProperties(ground);
    projections.set(ground.id, []);
    controller.reconcileAccess();
    expect(deps.state.ui.mode).toBe('normal');
    expect(deps.state.selection.selectedItemId).toBeNull();
    expect(deps.onBeginProperties).toHaveBeenCalledTimes(2);
    expect(deps.updateStatus).toHaveBeenLastCalledWith('This item action is no longer available.');
  });
  it('opens an edit session for editing but not inspection', () => {
    const { controller, deps, ground } = createFixture();
    controller.beginItemProperties(ground);
    expect(deps.onBeginProperties).toHaveBeenCalledTimes(1);
    controller.beginItemProperties(ground, true);
    expect(deps.onBeginProperties).toHaveBeenCalledTimes(2);
  });

  it('keeps held items distinguishable while selecting use, secondary use, edit, inspect, and manage actions', () => {
    const contexts: Array<{
      context: Exclude<SelectionContext, null>;
      expectedMode: GameMode;
      onSelect?: (fixture: ReturnType<typeof createFixture>) => void;
    }> = [
      { context: 'use', expectedMode: 'normal', onSelect: ({ deps }) => expect(deps.useItem).toHaveBeenCalledWith(expect.objectContaining({ id: 'held' })) },
      { context: 'secondaryUse', expectedMode: 'normal', onSelect: ({ deps }) => expect(deps.secondaryUseItem).toHaveBeenCalledWith(expect.objectContaining({ id: 'held' })) },
      { context: 'edit', expectedMode: 'itemProperties' },
      { context: 'inspect', expectedMode: 'itemProperties' },
      { context: 'manage', expectedMode: 'itemManageOptions' },
    ];

    for (const { context, expectedMode, onSelect } of contexts) {
      const fixture = createFixture();
      fixture.controller.beginItemSelection(context, [fixture.held, fixture.ground]);

      expect(fixture.deps.announceMenuEntry).toHaveBeenLastCalledWith('Select item', `${ITEM_TITLE}, held`);
      fixture.controller.handleSelectItemModeInput('Enter', 'Enter');
      expect(fixture.deps.state.ui.mode).toBe(expectedMode);
      onSelect?.(fixture);
    }
  });

  it('announces pickup and drop labels while matching initials against the base item label', () => {
    const fixture = createFixture();
    fixture.controller.beginItemSelection('pickupDrop', [fixture.held, fixture.ground]);

    expect(fixture.deps.announceMenuEntry).toHaveBeenLastCalledWith('Select item', `Drop ${ITEM_TITLE}, held`);
    fixture.controller.handleSelectItemModeInput('KeyT', 't');
    expect(fixture.deps.updateStatus).toHaveBeenLastCalledWith(`Pick up ${ITEM_TITLE}`);
    fixture.controller.handleSelectItemModeInput('Enter', 'Enter');
    expect(fixture.deps.pickupDropItem).toHaveBeenCalledOnce();
    expect(fixture.deps.pickupDropItem).toHaveBeenCalledWith(fixture.ground);

    fixture.controller.beginItemSelection('pickupDrop', [fixture.held, fixture.ground]);
    fixture.controller.handleSelectItemModeInput('Enter', 'Enter');
    expect(fixture.deps.pickupDropItem).toHaveBeenLastCalledWith(fixture.held);
  });

  it('acts on the selected second held item without selecting the first or a ground item', () => {
    const fixture = createFixture();
    const secondHeld = item('second-held', PLAYER_ID);
    fixture.deps.state.world.items.set(secondHeld.id, secondHeld);
    const candidates = [fixture.held, secondHeld, fixture.ground];

    fixture.controller.beginItemSelection('use', candidates);
    fixture.controller.handleSelectItemModeInput('ArrowDown', 'ArrowDown');
    expect(fixture.deps.updateStatus).toHaveBeenLastCalledWith(`${ITEM_TITLE}, held`);
    fixture.controller.handleSelectItemModeInput('Enter', 'Enter');
    expect(fixture.deps.useItem).toHaveBeenCalledWith(secondHeld);

    fixture.controller.beginItemSelection('pickupDrop', candidates);
    fixture.controller.handleSelectItemModeInput('ArrowDown', 'ArrowDown');
    expect(fixture.deps.updateStatus).toHaveBeenLastCalledWith(`Drop ${ITEM_TITLE}, held`);
    fixture.controller.handleSelectItemModeInput('Enter', 'Enter');
    expect(fixture.deps.pickupDropItem).toHaveBeenCalledWith(secondHeld);

    fixture.controller.beginItemSelection('inspect', candidates);
    fixture.controller.handleSelectItemModeInput('ArrowDown', 'ArrowDown');
    fixture.controller.handleSelectItemModeInput('Enter', 'Enter');
    expect(fixture.deps.state.selection.selectedItemId).toBe(secondHeld.id);
  });

  it('renders only management offers in server order and dispatches an unfamiliar original descriptor', () => {
    const { controller, deps, ground, projections } = createFixture();
    const action: ItemAction = { id: 'future.operation', label: 'Unfamiliar action', tooltip: 'Grid help', management: true,
      expectedRevision: 17, executor: { kind: 'interaction', action: { id: 'opaque.route', data: { token: 'original' } } } };
    const second: ItemAction = { ...action, id: 'another', label: 'Another action' };
    projections.set(ground.id, [{ id: 'delete', label: 'Hidden', tooltip: '' }, action, second]);
    expect(controller.getManagementOptions(ground)).toEqual([action, second]);
    controller.beginItemManagement(ground);
    expect(deps.announceMenuEntry).toHaveBeenLastCalledWith('Items', 'Unfamiliar action');
    controller.handleItemManageOptionsModeInput('Space', ' ');
    expect(deps.updateStatus).toHaveBeenLastCalledWith('Grid help');
    projections.set(ground.id, [{ ...action, expectedRevision: 18, executor: { kind: 'interaction', action: { id: 'opaque.route', data: { token: 'new' } } } }]);
    controller.handleItemManageOptionsModeInput('Enter', 'Enter');
    expect(deps.dispatchAction).toHaveBeenCalledWith(ground.id, action, expect.any(Function));
    expect(deps.dispatchAction.mock.lastCall![1]).toBe(action);
    expect(deps.requestActions).toHaveBeenCalledTimes(1);
    expect(deps.state.ui.mode).toBe('normal');
    expect(deps.signalingSend).not.toHaveBeenCalled();
  });

  it('navigates server order and reopens freshly only when the dispatcher cancels', () => {
    const { controller, deps, ground, projections } = createFixture();
    controller.beginItemManagement(ground);
    controller.handleItemManageOptionsModeInput('ArrowDown', 'ArrowDown');
    controller.handleItemManageOptionsModeInput('Enter', 'Enter');
    expect(deps.dispatchAction.mock.lastCall![1].id).toBe('delete');
    expect(deps.state.ui.mode).toBe('normal');
    projections.set(ground.id, [{ id: 'new', label: 'Fresh offer', tooltip: '', management: true }]);
    deps.dispatchAction.mock.lastCall![2]!();
    expect(deps.requestActions).toHaveBeenCalledTimes(2);
    expect(deps.announceMenuEntry).toHaveBeenLastCalledWith('Items', 'Fresh offer');
  });

  it.each(['reset', 'replacement', 'removed'] as const)('ignores generic cancellation after %s', reason => {
    const { controller, deps, ground } = createFixture();
    controller.beginItemManagement(ground);
    controller.handleItemManageOptionsModeInput('Enter', 'Enter');
    const cancel = deps.dispatchAction.mock.lastCall![2]!;
    if (reason === 'reset') controller.reset();
    if (reason === 'replacement') controller.beginItemProperties(ground, true);
    if (reason === 'removed') deps.state.world.items.delete(ground.id);
    const calls = deps.requestActions.mock.calls.length;
    cancel();
    expect(deps.requestActions).toHaveBeenCalledTimes(calls);
  });

  it('refuses a removed selected item instead of dispatching another row', () => {
    const { controller, deps, ground } = createFixture();
    controller.beginItemManagement(ground);
    deps.state.world.items.delete(ground.id);
    controller.handleItemManageOptionsModeInput('Enter', 'Enter');
    expect(deps.dispatchAction).not.toHaveBeenCalled();
    expect(deps.updateStatus).toHaveBeenLastCalledWith('Item no longer exists.');
    expect(deps.state.ui.mode).toBe('normal');
  });

  it('ignores a removed item while its management offers are loading', () => {
    const { controller, deps, ground } = createFixture();
    let complete: (() => void) | undefined;
    deps.requestActions.mockImplementationOnce((_id, apply) => { complete = apply; });
    controller.beginItemManagement(ground);
    deps.state.world.items.delete(ground.id);
    complete!();
    expect(deps.announceMenuEntry).not.toHaveBeenCalled();
    expect(deps.updateStatus).toHaveBeenLastCalledWith('Item no longer exists.');
  });

  it('keeps management keys inactive under another screen', () => {
    const { controller, deps, ground } = createFixture();
    controller.beginItemManagement(ground);
    deps.state.ui.mode = 'confirmYesNo';
    controller.handleItemManageOptionsModeInput('Enter', 'Enter');
    controller.handleItemManageOptionsModeInput('Escape', 'Escape');
    expect(deps.dispatchAction).not.toHaveBeenCalled();
    expect(deps.state.ui.mode).toBe('confirmYesNo');
  });

  it('does not select the next candidate when the selected item disappears', () => {
    const { controller, deps, ground, held } = createFixture();
    controller.beginItemSelection('use', [ground, held]);
    deps.state.world.items.delete(ground.id);
    controller.handleSelectItemModeInput('Enter', 'Enter');
    expect(deps.useItem).not.toHaveBeenCalled();
    expect(deps.updateStatus).toHaveBeenLastCalledWith('Item no longer exists.');
  });
});
