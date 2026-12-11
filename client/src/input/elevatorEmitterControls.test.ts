import { expect, it, vi } from 'vitest';
import { createInitialState } from '../state/gameState';
import { createDraftEntityBuilderController, elevatorBuilder } from './draftEntityBuilderController';
import type { OutgoingMessage } from '../network/protocol';
import type { SoundPickerRequest } from './soundLibraryController';

it('uses the shared sound picker and distinct outside effect target, retaining the property on return', () => {
  const state = createInitialState();
  state.session.builderCatalog.root = [{ id: 'elevator', label: 'Elevators', tooltip: '' }];
  state.session.serverCapabilities = ['elevator_authoring'];
  const fields = [
    { id: 'name', label: 'Name', valueType: 'text', tooltip: '', value: 'Car' },
    { id: 'outsideEmitSound', label: 'Outside emitted sound', valueType: 'sound', tooltip: '', value: 'sound:motor', displayValue: 'Motor' },
    { id: 'outsideEmitEffects', label: 'Outside emit effects', valueType: 'effects', tooltip: '', displayValue: '0 effects' },
    { id: 'emitEffects', label: 'Emit effects', valueType: 'effects', tooltip: '', displayValue: '0 effects' },
  ];
  state.session.builderCatalog.elevator = [{ id: 'add', label: 'Add elevator', tooltip: '' }, ...fields];
  const car = { id: 'car', name: 'Car', landingStopId: 'stop', stops: [{ id: 'stop', x: 0, y: 0, z: 0 }],
    emitSound: '', emitVolume: 100, emitRange: 15, emitSoundSpeed: 50, emitSoundTempo: 50, emitInitialDelay: 0, emitLoopDelay: 0,
    emitEffects: [], directional: false, facing: 0 };
  state.world.upsert('elevators', car);
  const send = vi.fn<(packet: OutgoingMessage) => void>();
  const picker = vi.fn((_request: SoundPickerRequest) => true);
  const effects = vi.fn((_target: string, _id: string, _back: () => void) => Object.assign(() => {}, { isActive: () => true }));
  const announceMenuEntry = vi.fn();
  const updateStatus = vi.fn();
  const controller = createDraftEntityBuilderController({ state, send, announceMenuEntry,
    updateStatus, blip: vi.fn(), cancel: vi.fn(), confirm: vi.fn(), applyTextInputEdit: vi.fn(), setReplaceTextOnNextType: vi.fn(),
    openOptionSelector: vi.fn(), openConfirmation: vi.fn(), openSoundPicker: picker, openEnvironmentEffects: effects }, vi.fn(), elevatorBuilder);
  const reply = () => controller.handleAuthoringResult({ ok: true, message: '', requestId: (send.mock.lastCall![0] as { requestId: string }).requestId,
    elevatorId: car.id, revision: 'car-1', draft: { ...car }, fields });
  controller.openList(car.id);
  controller.handleList('Enter', 'Enter');
  reply();
  controller.handleActions('ArrowDown', 'ArrowDown');
  controller.handleActions('Enter', 'Enter');
  expect(picker.mock.lastCall![0]).toMatchObject({ title: 'Outside emitted sound', purpose: 'ambiance', current: 'sound:motor', allowNone: true });
  picker.mock.lastCall![0].onSelect!('sound:motor-two');
  expect(send.mock.lastCall![0]).toMatchObject({ type: 'elevator_authoring', field: 'outsideEmitSound', value: 'sound:motor-two', expectedRevision: 'car-1' });
  reply();
  controller.handleActions('ArrowDown', 'ArrowDown');
  controller.handleActions('Enter', 'Enter');
  expect(effects.mock.lastCall!.slice(0, 2)).toEqual(['elevator_outside', 'car']);
  effects.mock.lastCall![2]();
  expect(updateStatus).toHaveBeenLastCalledWith('Outside emit effects: 0 effects');
  controller.handleActions('ArrowDown', 'ArrowDown');
  controller.handleActions('Enter', 'Enter');
  expect(effects.mock.lastCall!.slice(0, 2)).toEqual(['elevator', 'car']);
});
