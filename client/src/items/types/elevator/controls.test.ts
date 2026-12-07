import { describe, expect, it, vi } from 'vitest';
import { createOptionSelector } from '../../../input/optionSelector';
import { createInitialState, type WorldItem } from '../../../state/gameState';
import { createElevatorControls } from './controls';
import destinations from './destinations.fixture.json';

function setup(floors = [0, 20, 40]) {
  const state = createInitialState();
  const item: WorldItem = {
    id: 'car', type: 'elevator', title: 'Elevator', x: 5, y: 6, z: 0,
    createdBy: 'owner', updatedBy: 'owner', createdAt: 0, updatedAt: 0, version: 1,
    params: { floorZs: floors, currentZ: 20 }, capabilities: ['usable'], occupiedOffsets: [{ x: 0, y: 0 }],
  };
  state.world.upsert('items', item);
  function project(kind: keyof typeof destinations) {
    item.elevatorControls = { ...destinations[kind], options: destinations[kind].options.filter(row => floors.includes(Number(row.id))) };
    state.world.upsert('items', item);
  }
  project('parked');
  state.player.occupyElevator(item.id);
  state.world.upsert('platforms', { id: 'studio', name: 'Studio', z: 20, startX: 0, startY: 0, endX: 10, endY: 10 });
  state.world.upsert('platforms', { id: 'ground', name: 'Ground', z: 0, startX: 0, startY: 0, endX: 10, endY: 10 });
  const announceMenuEntry = vi.fn();
  const updateStatus = vi.fn();
  const send = vi.fn();
  const selector = createOptionSelector({ state: state.ui, announceMenuEntry, updateStatus, blip: vi.fn(), cancel: vi.fn() });
  const controls = createElevatorControls({ state, choose: selector.open, closeChoice: selector.close, refreshChoice: selector.refresh, send, updateStatus });
  return { state, item, controls, selector, announceMenuEntry, updateStatus, send, project };
}

describe('elevator floor controls', () => {
  it('opens the shared selector after boarding a multi-stop car and requests the chosen elevation', () => {
    const { controls, selector, announceMenuEntry, updateStatus, send, state } = setup();
    controls.handleStatus({ type: 'item_elevator_status', itemId: 'car', event: 'entered', z: 20 });
    expect(announceMenuEntry).toHaveBeenCalledWith('Choose floor, current stop Studio, 20', 'Ground, 0, down');
    selector.handleInput('ArrowDown', 'ArrowDown');
    expect(updateStatus).toHaveBeenLastCalledWith('open air, 40, up');
    selector.handleInput('Enter', 'Enter');
    expect(send).toHaveBeenCalledWith({ type: 'elevator_select_floor', itemId: 'car', z: 40 });
    expect(state.ui.mode).toBe('normal');
    expect(state.player.elevatorItemId).toBe('car');
  });

  it('lets Escape dismiss the list and the cabin command reopen it', () => {
    const { controls, selector, send, state } = setup();
    controls.open();
    selector.handleInput('Escape', 'Escape');
    expect(state.player.elevatorItemId).toBe('car');
    expect(send).not.toHaveBeenCalled();
    controls.open();
    expect(state.ui.mode).toBe('optionSelect');
  });

  it('rechecks the projected destination when the displayed list is stale', () => {
    const { controls, state, item, selector, send, updateStatus } = setup();
    controls.open();
    const projected = item.elevatorControls!;
    state.world.upsert('items', { ...item, elevatorControls: { ...projected, options: projected.options.filter(option => option.id !== '0') } });
    selector.handleInput('Enter', 'Enter');
    expect(send).not.toHaveBeenCalled();
    expect(updateStatus).toHaveBeenLastCalledWith('This elevator stop is no longer available.');
  });

  it('does not open a two-stop selection automatically', () => {
    const { controls, item, announceMenuEntry } = setup([0, 40]);
    item.elevatorControls!.autoOpen = false;
    controls.handleStatus({ type: 'item_elevator_status', itemId: 'car', event: 'entered', z: 0 });
    expect(announceMenuEntry).not.toHaveBeenCalled();
  });

  it('refreshes the open floor list silently and reads the current options on demand', () => {
    const { controls, item, selector, updateStatus, announceMenuEntry, project } = setup();
    controls.open();
    item.params.currentZ = 40;
    project('arrived');
    controls.handleStatus({ type: 'item_elevator_status', itemId: 'car', event: 'arrived', z: 40 });
    expect(announceMenuEntry).toHaveBeenCalledExactlyOnceWith('Choose floor, current stop Studio, 20', 'Ground, 0, down');
    expect(updateStatus).not.toHaveBeenCalled();
    selector.handleInput('ArrowDown', 'ArrowDown');
    expect(updateStatus).toHaveBeenCalledExactlyOnceWith('Studio, 20, down');
    selector.handleInput('Space', ' ');
    expect(updateStatus).toHaveBeenLastCalledWith('Request this elevator stop at height 20.');
  });

  it('describes travel height and lets a rider request the departure stop again', () => {
    const { controls, item, state, selector, announceMenuEntry, send, project } = setup();
    item.params.state = 'moving';
    item.params.targetZ = 40;
    project('moving');
    state.player.applyPosition({ ...state.player.snapshot, z: 25 });
    controls.open();
    expect(announceMenuEntry).toHaveBeenLastCalledWith('Choose floor, traveling to open air, 40', 'Ground, 0, below destination');
    selector.handleInput('ArrowDown', 'ArrowDown');
    selector.handleInput('Enter', 'Enter');
    expect(send).toHaveBeenCalledWith({ type: 'elevator_select_floor', itemId: 'car', z: 20 });
  });

  it('refreshes on departure and arrival without losing the highlighted destination', () => {
    const { controls, item, state, selector, announceMenuEntry, send, project } = setup([0, 20, 40, 60]);
    controls.open();
    selector.handleInput('ArrowDown', 'ArrowDown');
    selector.handleInput('ArrowDown', 'ArrowDown');
    item.params.state = 'moving';
    item.params.targetZ = 40;
    project('moving');
    state.player.applyPosition({ ...state.player.snapshot, z: 20 });

    controls.reconcile();

    expect(announceMenuEntry).toHaveBeenCalledOnce();
    state.player.applyPosition({ ...state.player.snapshot, z: 25 });
    controls.handleStatus({ type: 'item_elevator_status', itemId: 'car', event: 'moving', z: 25 });
    controls.reconcile();
    expect(announceMenuEntry).toHaveBeenCalledOnce();

    item.params.state = 'arriving';
    item.params.currentZ = 40;
    project('arrived');
    item.params.targetZ = null;
    controls.reconcile();
    controls.handleStatus({ type: 'item_elevator_status', itemId: 'car', event: 'arrived', z: 40 });
    expect(announceMenuEntry).toHaveBeenCalledOnce();
    selector.handleInput('Enter', 'Enter');
    expect(send).toHaveBeenCalledWith({ type: 'elevator_select_floor', itemId: 'car', z: 60 });
  });

  it('does not replace a newer selector when the car departs', () => {
    const { controls, item, selector, announceMenuEntry, project } = setup();
    controls.open();
    const onSelect = vi.fn();
    selector.open({ title: 'Other menu', options: [{ id: 'other', label: 'Other' }], onSelect, onCancel: vi.fn() });
    item.params.state = 'moving';
    item.params.targetZ = 40;
    project('moving');
    controls.reconcile();
    expect(announceMenuEntry).toHaveBeenLastCalledWith('Other menu', 'Other');
    selector.handleInput('Enter', 'Enter');
    expect(onSelect).toHaveBeenCalledWith('other');
  });

  it('closes its list after exit and does not close another feature’s selector', () => {
    const { controls, selector, state, send } = setup();
    controls.open();
    state.player.occupyElevator(null);
    controls.reconcile();
    expect(state.ui.mode).toBe('normal');
    selector.handleInput('Enter', 'Enter');
    expect(send).not.toHaveBeenCalled();
    state.player.occupyElevator('car');
    controls.open();
    selector.open({ title: 'Another selector', options: [{ id: 'other', label: 'Other' }], onSelect: vi.fn(), onCancel: vi.fn() });
    state.player.occupyElevator(null);
    controls.reconcile();
    expect(state.ui.mode).toBe('optionSelect');
  });
});
