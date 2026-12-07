import { ItemSelection } from './itemSelection';
import { InterfaceState } from '../state/interfaceState';
import type { CoordinateEditorRequest } from '../input/coordinateEditor';
import { applyTextInput, mapTextInputKey, shouldReplaceCurrentText } from '../input/textInput';
import type { SoundPickerRequest } from '../input/soundLibraryController';
﻿import { describe, expect, it, vi } from 'vitest';
import { createItemPropertyEditor } from './itemPropertyEditor';
import { createItemPropertyPresentation } from './itemPropertyPresentation';
import { applyServerItemUiDefinitions, getItemPropertyMetadata, itemPropertyLabel } from './itemRegistry';
import type { WorldItem } from '../state/gameState';

function setup(overrides: Partial<Parameters<typeof createItemPropertyEditor>[0]> = {}) {
  applyServerItemUiDefinitions({
    itemTypes: [
      {
        type: 'elevator',
        editableProperties: ['speed', 'enabled', 'doorOpenSeconds', 'title'],
        propertyMetadata: {
          title: { valueType: 'text', minLength: 1, maxLength: 80 },
          enabled: { valueType: 'boolean' },
          speed: { valueType: 'number', range: { min: 0.1, max: 1000, step: 0.1 } },
          doorOpenSeconds: { valueType: 'number', range: { min: 0.1, max: 1000, step: 0.1 } },
        },
      },
      {
        type: 'widget',
        editableProperties: ['width', 'depth', 'height'],
        propertyMetadata: Object.fromEntries([
          ['width', 'Width', 'east'],
          ['depth', 'Depth', 'north'],
          ['height', 'Height', 'up'],
        ].map(([key, label, direction]) => [key, {
          label,
          valueType: 'number',
          range: { min: 1, max: 1000, step: 1 },
          tooltip: `Size in squares, expanding ${direction} from the current square.`,
        }])),
      },
      {
        type: 'teleporter',
        editableProperties: ['destination'],
        propertyMetadata: { destination: { label: 'Destination', valueType: 'text', maxLength: 100 } },
      },
    ],
  });
  const presentation = createItemPropertyPresentation();
  const item: WorldItem = {
    id: 'car', type: 'elevator', title: 'Studio elevator',
    x: 0, y: 0, z: 0, createdBy: 'self', updatedBy: 'self',
    createdAt: 1, updatedAt: 1, version: 1,
    capabilities: [], carrierId: null, occupiedOffsets: [{ x: 0, y: 0 }],
    params: { speed: 10, enabled: true, doorOpenSeconds: 5 },
    editorFields: [
      { id: 'speed', value: 10, displayValue: '10' }, { id: 'enabled', value: true, displayValue: 'on' },
      { id: 'doorOpenSeconds', value: 5, displayValue: '5' }, { id: 'title', value: 'Studio elevator', displayValue: 'Studio elevator' },
    ],
  };
  const ui = new InterfaceState();
  ui.mode = 'itemProperties';
  const selection = new ItemSelection(); selection.openProperties(item.id, ['speed', 'enabled', 'doorOpenSeconds']);
  const state = {
    ui, selection,
    world: { items: new Map([[item.id, item]]) },
  };
  const signalingSend = vi.fn();
  const updateStatus = vi.fn();
  const sfxUiCancel = vi.fn();
  const sfxUiBlip = vi.fn();
  let coordinateRequest: CoordinateEditorRequest | null = null;
  const openCoordinates = vi.fn((request: CoordinateEditorRequest) => { coordinateRequest = request; state.ui.mode = 'coordinateEditor'; });
  let replace = false;
  const editor = createItemPropertyEditor({
    selection,
    openCoordinates, closeCoordinates: () => { coordinateRequest = null; },
    isCoordinatesActive: request => coordinateRequest === request,
    state, signalingSend, updateStatus, sfxUiCancel, sfxUiBlip,
    ...presentation,
    itemPropertyLabel,
    getItemPropertyOptionValues: () => undefined,
    openOptionSelector: vi.fn(),
    getItemPropertyMetadata,
    applyTextInputEdit: (code, key, limit) => {
      const decision = shouldReplaceCurrentText(code, key, replace); replace = decision.replaceTextOnNextType;
      const typed = decision.shouldReplace ? { newString: key, newCursorPos: key.length } : applyTextInput(mapTextInputKey(code, key), state.ui.nicknameInput, state.ui.cursorPos, limit);
      state.ui.nicknameInput = typed.newString; state.ui.cursorPos = typed.newCursorPos;
    }, setReplaceTextOnNextType: value => { replace = value; },
    ...overrides,
  });
  function reply(ok = true, params: Record<string, unknown> = {}, message = 'Updated.') {
    Object.assign(item.params, params);
    for (const row of item.editorFields ?? []) {
      row.value = item.params[row.id] as string | number | boolean ?? row.value;
      row.displayValue = item.display?.[row.id] ?? (typeof row.value === 'boolean' ? row.value ? 'on' : 'off' : String(row.value));
    }
    const request = signalingSend.mock.lastCall![0];
    editor.handleActionResult({ type: 'item_action_result', action: 'update', ok, message, itemId: item.id, requestId: request.requestId });
  }
  return { item, state, signalingSend, updateStatus, sfxUiCancel, sfxUiBlip, editor, reply, openCoordinates };
}

describe('accepted item property feedback', () => {
  it('uses projected sound purpose and the version observed when the picker opened', () => {
    let request: SoundPickerRequest | undefined;
    const t = setup({ openSoundPicker: value => { request = value; return true; }, isSoundPickerActive: value => value === request });
    applyServerItemUiDefinitions({ itemTypes: [{ type: 'widget', editableProperties: ['useSound'], propertyMetadata: { useSound: { valueType: 'sound', soundPurpose: 'one-shot' } } }] });
    t.item.type = 'widget'; t.item.params.useSound = 'old'; t.item.editorFields = [{ id: 'useSound', value: 'old', displayValue: 'old' }]; t.state.selection.setPropertyKeys(['useSound']);
    t.editor.handleItemPropertiesModeInput('Enter', 'Enter'); expect(request?.purpose).toBe('one-shot');
    t.item.version = 2; request!.onSelect!('new');
    expect(t.signalingSend.mock.lastCall![0].fieldEdit).toMatchObject({ field: 'useSound', value: 'new', expectedVersion: 1 });
  });

  it('releases only the owned effect lease and ignores its return callback after reset', () => {
    let back: (() => void) | undefined, active = true; const release = vi.fn(() => { active = false; });
    const lease = Object.assign(release, { isActive: () => active });
    const t = setup({ openEffects: (_id, close) => { back = close; return lease; } });
    applyServerItemUiDefinitions({ itemTypes: [{ type: 'widget', editableProperties: ['emitEffects'], propertyMetadata: { emitEffects: { valueType: 'effects' } } }] });
    t.item.type = 'widget'; t.item.editorFields = [{ id: 'emitEffects', value: 0 }]; t.state.selection.setPropertyKeys(['emitEffects']);
    t.editor.handleItemPropertiesModeInput('Enter', 'Enter'); t.state.ui.mode = 'effectSelect'; expect(t.editor.ownsCurrentScreen()).toBe(true);
    t.editor.reset(); t.state.ui.mode = 'normal'; t.updateStatus.mockClear(); back!();
    expect(release).toHaveBeenCalledOnce(); expect(t.state.ui.mode).toBe('normal'); expect(t.updateStatus).not.toHaveBeenCalled();
  });

  it('normalizes typed fractions through the shared item entry policy and reads the accepted result once', () => {
    const t = setup(); t.item.type = 'widget'; t.item.params = { width: 1 };
    t.item.editorFields = [{ id: 'width', value: 1, displayValue: '1' }]; t.state.selection.setPropertyKeys(['width']);
    t.editor.handleItemPropertiesModeInput('Enter', 'Enter');
    for (const key of '6.5') t.editor.handleItemPropertyEditModeInput('', key, false);
    expect(t.editor.getTextEntry()).toMatchObject({ value: '6.5', maxLength: 64 });
    t.updateStatus.mockClear(); t.sfxUiBlip.mockClear(); t.editor.handleItemPropertyEditModeInput('Enter', 'Enter', false);
    expect(t.signalingSend.mock.lastCall![0].fieldEdit).toMatchObject({ field: 'width', value: 7, expectedVersion: 1 });
    expect(t.updateStatus).not.toHaveBeenCalled(); t.reply(true, { width: 7 });
    expect(t.updateStatus.mock.calls).toEqual([['7']]); expect(t.sfxUiBlip).toHaveBeenCalledOnce();
  });

  it('keeps a queued typed draft after an earlier relative acknowledgment and stale denial', () => {
    const t = setup(); t.editor.handleItemPropertiesModeInput('ArrowRight', 'ArrowRight');
    t.editor.handleItemPropertiesModeInput('Enter', 'Enter'); t.state.ui.nicknameInput = '20.333'; t.editor.handleItemPropertyEditModeInput('Enter', 'Enter', false);
    expect(t.signalingSend).toHaveBeenCalledOnce(); t.item.version = 2; t.reply(true, { speed: 10.1 });
    expect(t.signalingSend.mock.lastCall![0].fieldEdit).toMatchObject({ field: 'speed', value: 20.3, expectedVersion: 1 });
    t.updateStatus.mockClear();
    t.reply(false, {}, 'Item changed. Review and retry.');
    expect(t.state.ui.mode).toBe('itemPropertyEdit'); expect(t.editor.getTextEntry()?.value).toBe('20.333');
    expect(t.updateStatus).toHaveBeenCalledExactlyOnceWith('Item changed. Review and retry.');
    t.editor.handleItemPropertyEditModeInput('Enter', 'Enter', false);
    expect(t.signalingSend.mock.lastCall![0].fieldEdit.expectedVersion).toBe(2);
  });

  it('rechecks live scalar limits and field withdrawal without writing from the old editor', () => {
    const t = setup(); t.editor.handleItemPropertiesModeInput('Enter', 'Enter');
    getItemPropertyMetadata('elevator', 'speed')!.range!.max = 11; t.state.ui.nicknameInput = '12';
    t.editor.handleItemPropertyEditModeInput('Enter', 'Enter', false);
    expect(t.signalingSend).not.toHaveBeenCalled(); expect(t.updateStatus).toHaveBeenLastCalledWith('speed must be between 0.1 and 11.');
    t.item.editorFields = []; t.editor.reconcile();
    expect(t.state.ui.mode).toBe('itemProperties'); expect(t.editor.getTextEntry()).toBeNull();
    expect(t.updateStatus).toHaveBeenLastCalledWith('This property is no longer editable.');
  });

  it('drops only the older rejected field session and preserves a newly queued absolute draft', () => {
    const t = setup(); t.editor.handleItemPropertiesModeInput('Enter', 'Enter'); t.state.ui.nicknameInput = '11'; t.editor.handleItemPropertyEditModeInput('Enter', 'Enter', false);
    t.editor.handleItemPropertiesModeInput('Enter', 'Enter'); t.state.ui.nicknameInput = '12'; t.editor.handleItemPropertyEditModeInput('Enter', 'Enter', false);
    t.reply(false, {}, 'Old rejection.');
    expect(t.signalingSend).toHaveBeenCalledTimes(2); expect(t.signalingSend.mock.lastCall![0].fieldEdit.value).toBe(12);
    t.reply(false, {}, 'Current rejection.'); expect(t.editor.getTextEntry()?.value).toBe('12');
    expect(t.updateStatus).toHaveBeenLastCalledWith('Current rejection.');
  });
  it('submits a teleporter draft and announces the accepted coordinates once', () => {
    const { editor, state, item, signalingSend, updateStatus } = setup();
    item.type = 'teleporter';
    item.params = { destination: '0, 0, 0' };
    item.editorFields = [{ id: 'destination', value: '0, 0, 0', displayValue: '0, 0, 0' }];
    state.selection.setPropertyKeys(['destination']);
    editor.handleItemPropertiesModeInput('Enter', 'Enter');
    state.ui.nicknameInput = '+041, 6, 40';
    updateStatus.mockClear();
    editor.handleItemPropertyEditModeInput('Enter', 'Enter', false);
    const request = signalingSend.mock.lastCall![0];
    expect(request.fieldEdit).toEqual({ field: 'destination', operation: 'set', value: '+041, 6, 40', expectedVersion: 1 });
    expect(updateStatus).not.toHaveBeenCalled();
    editor.handleActionResult({
      type: 'item_action_result', action: 'update', ok: true, message: 'Updated.',
      itemId: item.id, requestId: request.requestId,
      acceptedField: { id: 'destination', value: '41, 6, 40', displayValue: '41, 6, 40' },
    });
    expect(state.ui.mode).toBe('itemProperties');
    expect(updateStatus.mock.calls).toEqual([['41, 6, 40']]);
  });

  it('restores rejected text and only retries against the reviewed version', () => {
    const { editor, state, item, reply, signalingSend, updateStatus } = setup();
    state.selection.setPropertyKeys(['title']);
    item.editorFields = [{ id: 'title', value: item.title }];
    editor.handleItemPropertiesModeInput('Enter', 'Enter');
    state.ui.nicknameInput = 'My draft';
    item.title = 'Another editor';
    item.editorFields = [{ id: 'title', value: item.title, displayValue: item.title }];
    item.version++;
    editor.handleItemPropertyEditModeInput('Enter', 'Enter', false);
    expect(signalingSend.mock.lastCall![0].fieldEdit.expectedVersion).toBe(1);
    updateStatus.mockClear();
    reply(false, {}, 'Item changed. Review and retry.');
    expect(state.ui.nicknameInput).toBe('My draft');
    expect(updateStatus).toHaveBeenCalledExactlyOnceWith('Item changed. Review and retry.');
    expect(signalingSend).toHaveBeenCalledTimes(1);
    editor.handleItemPropertyEditModeInput('Enter', 'Enter', false);
    expect(signalingSend.mock.lastCall![0].fieldEdit).toMatchObject({ value: 'My draft', expectedVersion: 2 });
  });
  it('sends relative edits for projected fields without predicting the new value', () => {
    const { editor, item, signalingSend } = setup();
    item.editorFields = [{ id: 'speed', value: 10 }];
    editor.handleItemPropertiesModeInput('ArrowRight', 'ArrowRight');
    expect(signalingSend).toHaveBeenCalledWith(expect.objectContaining({
      type: 'item_update', fieldEdit: { field: 'speed', operation: 'next' },
    }));
  });
  it('ignores an earlier edit result and discards queued adjustments after reset', () => {
    const { editor, signalingSend, updateStatus, reply } = setup();
    editor.handleItemPropertiesModeInput('ArrowRight', 'ArrowRight');
    editor.handleItemPropertiesModeInput('ArrowRight', 'ArrowRight');
    editor.reset();
    reply(true, { speed: 10.1 });
    expect(signalingSend).toHaveBeenCalledTimes(1);
    expect(updateStatus).not.toHaveBeenCalled();
  });

  it('reads property help through the shared Space control', () => {
    const { editor, updateStatus, signalingSend, sfxUiBlip } = setup();
    editor.handleItemPropertiesModeInput('Space', ' ');
    expect(updateStatus).toHaveBeenLastCalledWith(expect.stringContaining('speed'));
    expect(sfxUiBlip).toHaveBeenCalledOnce();
    expect(signalingSend).not.toHaveBeenCalled();
  });

  it('waits for confirmation before speaking an Enter toggle and suppresses the upsert echo', () => {
    const { editor, updateStatus, signalingSend, reply } = setup();
    editor.handleItemPropertiesModeInput('ArrowDown', 'ArrowDown'); updateStatus.mockClear();
    editor.handleItemPropertiesModeInput('Enter', 'Enter');
    expect(updateStatus).not.toHaveBeenCalled();
    expect(signalingSend.mock.lastCall![0].fieldEdit).toEqual({ field: 'enabled', operation: 'next' });
    reply(true, { enabled: false });
    expect(updateStatus.mock.calls).toEqual([['off']]);
  });

  it('accumulates rapid presses using each server-accepted value', () => {
    const { editor, signalingSend, updateStatus, reply } = setup();
    editor.handleItemPropertiesModeInput('ArrowRight', 'ArrowRight');
    editor.handleItemPropertiesModeInput('ArrowRight', 'ArrowRight');
    expect(signalingSend).toHaveBeenCalledTimes(1);
    expect(updateStatus).not.toHaveBeenCalled();
    reply(true, { speed: 10.1 });
    expect(signalingSend.mock.lastCall![0].fieldEdit).toEqual({ field: 'speed', operation: 'next' });
    reply(true, { speed: 10.2 });
    expect(updateStatus.mock.calls).toEqual([['10.1'], ['10.2']]);
  });

  it('drops subsequent requests after rejection and speaks the reason', () => {
    const { editor, signalingSend, updateStatus, sfxUiCancel, reply } = setup();
    editor.handleItemPropertiesModeInput('ArrowRight', 'ArrowRight');
    editor.handleItemPropertiesModeInput('ArrowRight', 'ArrowRight');
    reply(false, {}, 'The item footprint does not fit on the platforms.');
    expect(signalingSend).toHaveBeenCalledTimes(1);
    expect(updateStatus.mock.calls).toEqual([['The item footprint does not fit on the platforms.']]);
    expect(sfxUiCancel).toHaveBeenCalledOnce();
  });

  it('retains adjustments to another row without announcing the previous row on acknowledgement', () => {
    const { editor, signalingSend, updateStatus, reply } = setup();
    editor.handleItemPropertiesModeInput('ArrowRight', 'ArrowRight');
    editor.handleItemPropertiesModeInput('ArrowDown', 'ArrowDown');
    editor.handleItemPropertiesModeInput('Enter', 'Enter');
    updateStatus.mockClear();
    reply(true, { speed: 10.1 });
    expect(updateStatus).not.toHaveBeenCalled();
    expect(signalingSend.mock.lastCall![0].fieldEdit).toEqual({ field: 'enabled', operation: 'next' });
    reply(true, { enabled: false });
    expect(editor.selectedPropertyKey()).toBe('enabled');
    expect(updateStatus.mock.calls).toEqual([['off']]);
  });

  it('reads widget sizes through shared presentation and drops rejected repeated changes', () => {
    const { item, state, editor, signalingSend, updateStatus, reply } = setup();
    item.type = 'widget';
    item.editorFields = [{ id: 'width', value: 1 }, { id: 'depth', value: 1 }, { id: 'height', value: 1 }];
    item.x = 40;
    item.display = { width: '1', depth: '1', height: '1' };
    state.selection.setPropertyKeys(['width', 'depth', 'height']);
    editor.handleItemPropertiesModeInput('ArrowRight', 'ArrowRight');
    editor.handleItemPropertiesModeInput('ArrowRight', 'ArrowRight');
    expect(signalingSend.mock.lastCall![0].fieldEdit).toEqual({ field: 'width', operation: 'next' });
    expect(updateStatus).not.toHaveBeenCalled();
    reply(false, {}, 'The item footprint does not fit on the platforms.');
    expect(signalingSend).toHaveBeenCalledTimes(1);
    expect(updateStatus.mock.calls).toEqual([['The item footprint does not fit on the platforms.']]);
    editor.handleItemPropertiesModeInput('ArrowRight', 'ArrowRight');
    editor.handleItemPropertiesModeInput('ArrowRight', 'ArrowRight');
    item.endX = 41;
    item.display.width = '2';
    reply(true);
    expect(updateStatus).toHaveBeenLastCalledWith('2');
    expect(signalingSend.mock.lastCall![0].fieldEdit).toEqual({ field: 'width', operation: 'next' });
    item.endX = 42;
    item.display.width = '3';
    reply(true);
    expect(updateStatus).toHaveBeenLastCalledWith('3');
  });

  it('ignores late results after an editor session closes', () => {
    const { editor, signalingSend, updateStatus, reply } = setup();
    editor.handleItemPropertiesModeInput('ArrowRight', 'ArrowRight');
    editor.handleItemPropertiesModeInput('ArrowRight', 'ArrowRight');
    editor.handleItemPropertiesModeInput('Escape', 'Escape');
    updateStatus.mockClear();
    reply(false, {}, 'An old rejection.');
    expect(updateStatus).not.toHaveBeenCalled();
    expect(signalingSend).toHaveBeenCalledTimes(1);
  });

  it('continues another property after a rejected adjustment', () => {
    const { editor, signalingSend, updateStatus, reply } = setup();
    editor.handleItemPropertiesModeInput('ArrowRight', 'ArrowRight');
    editor.handleItemPropertiesModeInput('ArrowRight', 'ArrowRight');
    editor.handleItemPropertiesModeInput('ArrowDown', 'ArrowDown'); editor.handleItemPropertiesModeInput('ArrowDown', 'ArrowDown'); updateStatus.mockClear();
    editor.handleItemPropertiesModeInput('ArrowRight', 'ArrowRight');
    reply(false, {}, 'Speed rejected.');
    expect(signalingSend).toHaveBeenCalledTimes(2);
    expect(signalingSend.mock.lastCall![0].fieldEdit).toEqual({ field: 'doorOpenSeconds', operation: 'next' });
    reply(true, { doorOpenSeconds: 5.1 });
    expect(updateStatus.mock.calls).toEqual([['Speed rejected.'], ['5.1']]);
  });

  it('submits typed values through the same acknowledgement path', () => {
    const { editor, state, signalingSend, updateStatus, reply } = setup();
    editor.handleItemPropertiesModeInput('Enter', 'Enter');
    state.ui.nicknameInput = '12.3';
    updateStatus.mockClear();
    editor.handleItemPropertyEditModeInput('Enter', 'Enter', false);
    expect(signalingSend.mock.lastCall![0].fieldEdit).toEqual({ field: 'speed', operation: 'set', value: 12.3, expectedVersion: 1 });
    expect(updateStatus).not.toHaveBeenCalled();
    reply(true, { speed: 12.3 });
    expect(updateStatus.mock.calls).toEqual([['12.3']]);
  });

  it('uses the size for navigation, Space help, typed editing and confirmation', () => {
    const { item, state, editor, signalingSend, updateStatus, reply } = setup();
    item.type = 'widget';
    item.editorFields = [{ id: 'width', value: 6 }, { id: 'depth', value: 1 }, { id: 'height', value: 1 }];
    item.x = 40;
    item.y = -10;
    item.endX = 45;
    item.display = { width: '6', depth: '1', height: '1' };
    state.selection.setPropertyKeys(['width', 'depth', 'height']);
    editor.handleItemPropertiesModeInput('ArrowDown', 'ArrowDown');
    expect(updateStatus).toHaveBeenLastCalledWith('Depth: 1');
    editor.handleItemPropertiesModeInput('Space', ' ');
    expect(updateStatus).toHaveBeenLastCalledWith(expect.stringContaining('expanding north'));
    editor.handleItemPropertiesModeInput('ArrowUp', 'ArrowUp');
    editor.handleItemPropertiesModeInput('Enter', 'Enter');
    expect(state.ui.nicknameInput).toBe('6');
    editor.handleItemPropertyEditModeInput('ArrowUp', 'ArrowUp', false);
    expect(state.ui.nicknameInput).toBe('7');
    expect(signalingSend).not.toHaveBeenCalled();
    state.ui.nicknameInput = '8';
    updateStatus.mockClear();
    editor.handleItemPropertyEditModeInput('Enter', 'Enter', false);
    expect(signalingSend.mock.lastCall![0].fieldEdit).toEqual({ field: 'width', operation: 'set', value: 8, expectedVersion: 1 });
    expect(updateStatus).not.toHaveBeenCalled();
    item.endX = 47;
    item.display.width = '8';
    reply(true);
    expect(updateStatus.mock.calls).toEqual([['8']]);
  });

  it('keeps widget dimensions within the shared numeric editor range', () => {
    const { item, state, editor, signalingSend, updateStatus, sfxUiCancel, reply } = setup();
    item.type = 'widget';
    item.editorFields = [{ id: 'width', value: 1 }, { id: 'depth', value: 1 }, { id: 'height', value: 1 }];
    item.display = { width: '1', depth: '1', height: '1' };
    state.selection.setPropertyKeys(['height']);
    editor.handleItemPropertiesModeInput('ArrowLeft', 'ArrowLeft');
    expect(signalingSend.mock.lastCall![0].fieldEdit).toEqual({ field: 'height', operation: 'previous' });
    reply(false, {}, 'End of range.');
    expect(sfxUiCancel).toHaveBeenCalledOnce();
    signalingSend.mockClear();
    editor.handleItemPropertiesModeInput('Enter', 'Enter');
    state.ui.nicknameInput = '0';
    editor.handleItemPropertyEditModeInput('Enter', 'Enter', false);
    expect(updateStatus).toHaveBeenLastCalledWith(expect.stringContaining('between 1 and 1000'));
    expect(signalingSend).not.toHaveBeenCalled();
  });
});


describe('contextual property shortcuts', () => {
  it('serializes shortcuts against accepted canonical values and keeps rejection unchanged', () => {
    const { item, state, editor, signalingSend, reply, updateStatus } = setup();
    state.ui.mode = 'pianoUse';
    const onAccepted = vi.fn();
    const context = { isCurrent: () => true, onAccepted };
    editor.requestPropertyChange({ itemId: item.id, key: 'speed', code: 'ArrowRight', context });
    editor.requestPropertyChange({ itemId: item.id, key: 'speed', code: 'ArrowRight', context });
    expect(item.params.speed).toBe(10);
    expect(signalingSend).toHaveBeenCalledTimes(1);
    expect(onAccepted).not.toHaveBeenCalled();
    reply(true, { speed: 10.1 });
    expect(onAccepted).toHaveBeenCalledWith(item, '10.1');
    expect(signalingSend.mock.lastCall![0].fieldEdit).toEqual({ field: 'speed', operation: 'next' });
    reply(false, {}, 'Permission denied.');
    expect(item.params.speed).toBe(10.1);
    expect(onAccepted).toHaveBeenCalledOnce();
    expect(updateStatus).toHaveBeenLastCalledWith('Permission denied.');
  });

  it('ignores an old context acknowledgement without consuming a newer request', () => {
    const { item, state, editor, signalingSend, reply } = setup();
    state.ui.mode = 'pianoUse';
    let current = true;
    const oldAccepted = vi.fn();
    editor.requestPropertyChange({ itemId: item.id, key: 'speed', value: 20,
      context: { isCurrent: () => current, onAccepted: oldAccepted } });
    const oldRequest = signalingSend.mock.lastCall![0];
    current = false;
    const newAccepted = vi.fn();
    editor.requestPropertyChange({ itemId: item.id, key: 'speed', value: 30,
      context: { isCurrent: () => true, onAccepted: newAccepted } });
    editor.handleActionResult({ type: 'item_action_result', action: 'update', ok: true,
      itemId: item.id, requestId: oldRequest.requestId, message: 'Updated.' });
    expect(oldAccepted).not.toHaveBeenCalled();
    expect(newAccepted).not.toHaveBeenCalled();
    reply(true, { speed: 30 });
    expect(newAccepted).toHaveBeenCalledWith(item, '30');
  });
});

// Server counterpart: tests/test_item_field_edits.py::test_coordinate_editor_submission_rechecks_world_version_and_permission.
it('uses axis entry for a coordinate property and rechecks the captured version at Save', () => {
  const test = setup();
  applyServerItemUiDefinitions({ itemTypes: [{ type: 'teleporter', editableProperties: ['destination'], propertyMetadata: { destination: { valueType: 'coordinates', label: 'Destination', maxLength: 100 } } }] });
  test.item.type = 'teleporter'; test.item.params = { destination: '0, 0, 0' };
  test.item.editorFields = [{ id: 'destination', value: '0, 0, 0' }];
  test.state.selection.setPropertyKeys(['destination']);
  test.editor.handleItemPropertiesModeInput('Enter', 'Enter');
  const request = test.openCoordinates.mock.lastCall![0]; const complete = vi.fn();
  expect(request.value).toBe('0, 0, 0');
  test.item.version = 2;
  test.item.params.destination = '9, 8, 0';
  test.item.editorFields = [{ id: 'destination', value: '9, 8, 0', displayValue: '9, 8, 0' }];
  request.onSubmit('-3, 4, 40', complete);
  expect(test.signalingSend.mock.lastCall?.[0].fieldEdit.expectedVersion).toBe(1);
  test.reply(false, {}, 'Item changed. Review and retry.');
  expect(complete).toHaveBeenCalledWith(false, 'Item changed. Review and retry.');
  request.onSubmit('-3, 4, 40', complete);
  expect(test.signalingSend.mock.lastCall?.[0].fieldEdit.expectedVersion).toBe(2);
  test.reply(true, { destination: '-3, 4, 40' });
  expect(complete).toHaveBeenLastCalledWith(true, '-3, 4, 40');
});

it('completes a coordinate draft rejection when its field offer disappears before Save', () => {
  const test = setup();
  applyServerItemUiDefinitions({ itemTypes: [{ type: 'teleporter', editableProperties: ['destination'], propertyMetadata: { destination: { valueType: 'coordinates', label: 'Destination', maxLength: 100 } } }] });
  test.item.type = 'teleporter'; test.item.params = { destination: '0, 0, 0' };
  test.item.editorFields = [{ id: 'destination', value: '0, 0, 0' }];
  test.state.selection.setPropertyKeys(['destination']);
  test.editor.handleItemPropertiesModeInput('Enter', 'Enter');
  const request = test.openCoordinates.mock.lastCall![0];
  test.item.editorFields = [];
  const complete = vi.fn();
  request.onSubmit('1, 2, 0', complete);
  expect(complete).toHaveBeenCalledWith(false, 'Destination is not editable.');
  expect(test.signalingSend).not.toHaveBeenCalled();
});

it('closes an owned coordinate draft when its item is deleted and ignores its completion', () => {
  const test = setup();
  applyServerItemUiDefinitions({ itemTypes: [{ type: 'teleporter', editableProperties: ['destination'], propertyMetadata: { destination: { valueType: 'coordinates', label: 'Destination' } } }] });
  test.item.type = 'teleporter'; test.item.params = { destination: '0, 0, 0' }; test.item.editorFields = [{ id: 'destination', value: '0, 0, 0' }]; test.state.selection.setPropertyKeys(['destination']);
  test.editor.handleItemPropertiesModeInput('Enter', 'Enter');
  const owner = test.openCoordinates.mock.lastCall![0]; const complete = vi.fn(); owner.onSubmit('1, 2, 0', complete);
  const request = test.signalingSend.mock.lastCall![0]; test.state.world.items.delete(test.item.id); test.editor.reconcile();
  expect(test.state.ui.mode).toBe('normal');
  test.editor.handleActionResult({ type: 'item_action_result', action: 'update', ok: true, message: 'Old', itemId: test.item.id, requestId: request.requestId });
  expect(complete).not.toHaveBeenCalled(); expect(test.editor.ownsCurrentScreen()).toBe(false);
});
