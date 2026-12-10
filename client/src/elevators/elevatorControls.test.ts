import { describe, expect, it, vi } from 'vitest';
import { createOptionSelector } from '../input/optionSelector';
import { createInitialState, type Elevator } from '../state/gameState';
import { createElevatorControls } from './elevatorControls';
import destinations from './destinations.fixture.json';

const STOPS = { ground: 0, studio: 20, forty: 40, sixty: 60 } as const;

function setup(floors = [0, 20, 40]) {
  const state = createInitialState();
  const stops = Object.entries(STOPS).filter(([, z]) => floors.includes(z)).map(([id, z]) => ({ id, x: 5, y: 6, z }));
  const elevator = { id: 'car', name: 'Elevator', stops, landingStopId: 'studio', live: { state: 'idle' } } as Elevator;
  function project(kind: keyof typeof destinations, live: Partial<NonNullable<Elevator['live']>> = {}) {
    const controls = { ...destinations[kind], options: destinations[kind].options.filter(row => stops.some(stop => stop.id === row.id)) };
    elevator.live = { ...elevator.live!, ...live, controls };
    state.world.upsert('elevators', { ...elevator });
  }
  project('parked');
  state.player.occupyElevator(elevator.id);
  const announceMenuEntry = vi.fn();
  const updateStatus = vi.fn();
  const send = vi.fn();
  const selector = createOptionSelector({ state: state.ui, announceMenuEntry, updateStatus, blip: vi.fn(), cancel: vi.fn() });
  const controls = createElevatorControls({ state, choose: selector.open, closeChoice: selector.close, refreshChoice: selector.refresh, send, updateStatus });
  return { state, elevator, controls, selector, announceMenuEntry, updateStatus, send, project };
}

const status = (event: 'entered' | 'moving' | 'arrived' | 'choose', z: number) => ({ type: 'elevator_status' as const, elevatorId: 'car', event, z });

describe('elevator stop controls', () => {
  it('opens the shared selector after boarding a multi-stop car and requests the chosen elevation', () => {
    const { controls, selector, announceMenuEntry, updateStatus, send, state } = setup();
    controls.handleStatus(status('entered', 20));
    expect(announceMenuEntry).toHaveBeenCalledWith('Choose floor, current stop Studio, 20', 'Ground, 0, down');
    selector.handleInput('ArrowDown', 'ArrowDown');
    expect(updateStatus).toHaveBeenLastCalledWith('open air, 40, up');
    selector.handleInput('Enter', 'Enter');
    expect(send).toHaveBeenCalledWith({ type: 'elevator_select_stop', elevatorId: 'car', stopId: 'forty' });
    expect(state.ui.mode).toBe('normal');
    expect(state.player.elevatorId).toBe('car');
  });

  it('lets Escape dismiss the list and the cabin command reopen it', () => {
    const { controls, selector, send, state } = setup();
    controls.open();
    selector.handleInput('Escape', 'Escape');
    expect(state.player.elevatorId).toBe('car');
    expect(send).not.toHaveBeenCalled();
    controls.open();
    expect(state.ui.mode).toBe('optionSelect');
  });

  it('reopens the list when Enter is pressed in a shut car, starting with Open door', () => {
    const { controls, selector, send, state, elevator, announceMenuEntry } = setup();
    controls.open();
    selector.handleInput('Escape', 'Escape');
    // The grid's projection for a shut, idle car starts with Open door.
    elevator.live = { ...elevator.live!, controls: destinations.parked };
    state.world.upsert('elevators', { ...elevator });
    controls.handleStatus(status('choose', 20));
    expect(state.ui.mode).toBe('optionSelect');
    expect(announceMenuEntry).toHaveBeenLastCalledWith('Choose floor, current stop Studio, 20', 'Open door');
    selector.handleInput('Enter', 'Enter');
    expect(send).toHaveBeenLastCalledWith({ type: 'elevator_select_stop', elevatorId: 'car', stopId: 'open-door' });
  });

  it('rechecks the projected destination when the displayed list is stale', () => {
    const { controls, state, elevator, selector, send, updateStatus } = setup();
    controls.open();
    const projected = elevator.live!.controls!;
    state.world.upsert('elevators', { ...elevator, live: { ...elevator.live!, controls: { ...projected, options: projected.options.filter(option => option.id !== 'ground') } } });
    selector.handleInput('Enter', 'Enter');
    expect(send).not.toHaveBeenCalled();
    expect(updateStatus).toHaveBeenLastCalledWith('This elevator stop is no longer available.');
  });

  it('does not open a two-stop selection automatically', () => {
    const { controls, elevator, announceMenuEntry } = setup([0, 40]);
    elevator.live!.controls!.autoOpen = false;
    controls.handleStatus(status('entered', 0));
    expect(announceMenuEntry).not.toHaveBeenCalled();
  });

  it('refreshes the open floor list silently and reads the current options on demand', () => {
    const { controls, selector, updateStatus, announceMenuEntry, project } = setup();
    controls.open();
    project('arrived');
    controls.handleStatus(status('arrived', 40));
    expect(announceMenuEntry).toHaveBeenCalledExactlyOnceWith('Choose floor, current stop Studio, 20', 'Ground, 0, down');
    expect(updateStatus).not.toHaveBeenCalled();
    selector.handleInput('ArrowDown', 'ArrowDown');
    expect(updateStatus).toHaveBeenCalledExactlyOnceWith('Studio, 20, down');
    selector.handleInput('Space', ' ');
    expect(updateStatus).toHaveBeenLastCalledWith('Request this elevator stop at height 20.');
  });

  it('describes travel height and lets a rider request the departure stop again', () => {
    const { controls, state, selector, announceMenuEntry, send, project } = setup();
    project('moving', { state: 'moving', targetStopId: 'forty' });
    state.player.applyPosition({ ...state.player.snapshot, z: 25 });
    controls.open();
    expect(announceMenuEntry).toHaveBeenLastCalledWith('Choose floor, traveling to open air, 40', 'Ground, 0, below destination');
    selector.handleInput('ArrowDown', 'ArrowDown');
    selector.handleInput('Enter', 'Enter');
    expect(send).toHaveBeenCalledWith({ type: 'elevator_select_stop', elevatorId: 'car', stopId: 'studio' });
  });

  it('refreshes on departure and arrival without losing the highlighted destination', () => {
    const { controls, state, selector, announceMenuEntry, send, project } = setup([0, 20, 40, 60]);
    controls.open();
    selector.handleInput('ArrowDown', 'ArrowDown');
    selector.handleInput('ArrowDown', 'ArrowDown');
    project('moving', { state: 'moving', targetStopId: 'forty' });
    state.player.applyPosition({ ...state.player.snapshot, z: 20 });

    controls.reconcile();

    expect(announceMenuEntry).toHaveBeenCalledOnce();
    state.player.applyPosition({ ...state.player.snapshot, z: 25 });
    controls.handleStatus(status('moving', 25));
    controls.reconcile();
    expect(announceMenuEntry).toHaveBeenCalledOnce();

    project('arrived', { state: 'arriving', targetStopId: null });
    controls.reconcile();
    controls.handleStatus(status('arrived', 40));
    expect(announceMenuEntry).toHaveBeenCalledOnce();
    selector.handleInput('Enter', 'Enter');
    expect(send).toHaveBeenCalledWith({ type: 'elevator_select_stop', elevatorId: 'car', stopId: 'sixty' });
  });

  it('does not replace a newer selector when the car departs', () => {
    const { controls, selector, announceMenuEntry, project } = setup();
    controls.open();
    const onSelect = vi.fn();
    selector.open({ title: 'Other menu', options: [{ id: 'other', label: 'Other' }], onSelect, onCancel: vi.fn() });
    project('moving', { state: 'moving', targetStopId: 'forty' });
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
