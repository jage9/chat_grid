import { readFileSync } from 'node:fs';
import { setBuilderOrder } from './builderSort';
import { describe, expect, it, vi } from 'vitest';
import { createInitialState, type NamedRegion } from '../state/gameState';
import { projectFixture } from './rectangleProjection.fixture';
import { createWorldBuilderController } from './worldBuilderController';
import access from './builderAccess.fixture.json';

function setup() {
  const state = createInitialState();
  state.session.builderCatalog.root = access.structure;
  state.session.serverCapabilities = ['builder_action_ids'];
  state.session.builderCatalog.region = JSON.parse(readFileSync(new URL('../../../server/app/builder_fields/region.json', import.meta.url), 'utf8'));
  const put = state.world.upsert.bind(state.world);
  vi.spyOn(state.world, 'upsert').mockImplementation((kind, value) => put(kind, kind === 'regions' ? projectFixture(value as import('../state/gameState').NamedRegion, state.session.builderCatalog, 'region') : value));
  const send = vi.fn();
  const updateStatus = vi.fn();
  const openConfirmation = vi.fn();
  const announceMenuEntry = vi.fn();
  const stopEnvironmentEffects = vi.fn();
  const openEnvironmentEffects = vi.fn((_target: string, _id: string, _back: () => void) => {
    let active = true;
    state.ui.mode = 'effectSelect';
    return Object.assign(() => { if (active) { active = false; stopEnvironmentEffects(); } },
      { isActive: () => active && state.ui.mode === 'effectSelect' });
  });
  // Opening World Builder asks for the nearest-first order; these tests watch region edits.
  const readouts: { requestId: string; kind: string }[] = [];
  const sendEdit = (packet: Parameters<typeof send>[0]) => { if (packet.type === 'world_readout') readouts.push(packet); else send(packet); };
  const controller = createWorldBuilderController({
    state, send: sendEdit, openConfirmation, openEnvironmentEffects,
    updateStatus, announceMenuEntry, blip: vi.fn(), confirm: vi.fn(), cancel: vi.fn(),
    applyTextInputEdit: vi.fn(), setReplaceTextOnNextType: vi.fn(), openOptionSelector: vi.fn(),
  });
  controller.open();
  const acknowledged = new Set<string>();
  function acknowledge(result: Parameters<typeof controller.handleRegionActionResult>[0]) {
    const packet = send.mock.calls.map((call) => call[0]).find((entry) => !acknowledged.has(entry.requestId) && entry.type === `region_${result.action}`);
    expect(packet?.requestId).toEqual(expect.any(String));
    acknowledged.add(packet.requestId);
    controller.handleRegionActionResult({ ...result, requestId: packet.requestId });
  }
  return { acknowledge, announceMenuEntry, openEnvironmentEffects, stopEnvironmentEffects, controller, state, send, readouts, openConfirmation, updateStatus };
}

function openRegionList(controller: ReturnType<typeof createWorldBuilderController>) {
  controller.handleRoot('KeyR', 'r');
  controller.handleRoot('Enter', 'Enter');
}

function editFirstRegion(controller: ReturnType<typeof createWorldBuilderController>) {
  openRegionList(controller);
  controller.handleRegionList('ArrowDown', 'ArrowDown');
  controller.handleRegionList('Enter', 'Enter');
}

describe('named region builder', () => {
  it('reads the selected property help without changing the region', () => {
    const { controller, state, send, updateStatus } = setup();
    const region: NamedRegion = { id: 'new', name: 'Studio', startZ: 0, endZ: 0, startX: 1, startY: 1, endX: 2, endY: 2 };
    state.world.upsert('regions', region);
    editFirstRegion(controller);
    controller.handleRegionActions('Space', ' ');
    expect(updateStatus).toHaveBeenLastCalledWith(
      'Name the area announced by Navigation when entered and included in location readouts. Type: text. Max length: 100 characters. Editable.',
    );
    controller.handleRegionActions('ArrowDown', 'ArrowDown');
    expect(updateStatus).toHaveBeenLastCalledWith('Start X: 1');
    controller.handleRegionActions('Space', ' ');
    expect(updateStatus).toHaveBeenLastCalledWith(
      'Move the west boundary while keeping the east boundary fixed. Type: number. Range: -1000000 to 2 step 1. Editable.',
    );
    controller.handleRegionActions('KeyD', 'd');
    controller.handleRegionActions('Space', ' ');
    expect(updateStatus).toHaveBeenLastCalledWith('Delete this named region after confirmation.');
    expect(send).not.toHaveBeenCalled();
  });

  it('announces only the canonical name once after saving a rename', () => {
    const { acknowledge, controller, state, updateStatus } = setup();
    const region: NamedRegion = { id: 'new', name: 'Studio', startZ: 0, endZ: 0, startX: 1, startY: 1, endX: 2, endY: 2 };
    state.world.upsert('regions', region);
    editFirstRegion(controller);
    controller.handleRegionActions('Enter', '');
    state.ui.nicknameInput = 'Closet';
    updateStatus.mockClear();
    controller.handleRegionEdit('Enter', '');
    expect(updateStatus).not.toHaveBeenCalled();
    state.world.upsert('regions', { ...region, name: 'Closet' });
    acknowledge({ ok: true, action: 'update', regionId: region.id, message: 'Closet' });
    expect(updateStatus.mock.calls).toEqual([['Closet']]);
  });

  it('creates, renames and adjusts canonical geometry through the existing builder', () => {
    const { acknowledge, announceMenuEntry, controller, state, send, updateStatus } = setup();
    openRegionList(controller);
    expect(announceMenuEntry).toHaveBeenLastCalledWith('Regions', 'Add region');
    controller.handleRegionList('Space', ' ');
    expect(updateStatus).toHaveBeenLastCalledWith('Create a one-cell named region at your current position.');
    controller.handleRegionList('Enter', 'Enter');
    expect(send).toHaveBeenLastCalledWith({ requestId: expect.any(String), type: 'region_add' });
    const region: NamedRegion = { id: 'new', name: 'Region', startZ: 0, endZ: 0, startX: 1, startY: 1, endX: 1, endY: 1 };
    state.world.upsert('regions', region);
    acknowledge({ ok: true, action: 'add', regionId: region.id, message: 'Added Region.' });
    expect(state.ui.mode).toBe('worldBuilderRegionActions');
    controller.handleRegionActions('Enter', 'Enter');
    state.ui.nicknameInput = 'Studio';
    controller.handleRegionEdit('Enter', 'Enter');
    expect(send).toHaveBeenLastCalledWith({ requestId: expect.any(String), type: 'region_update', regionId: region.id, field: 'name', value: 'Studio', expectedRevision: expect.any(String) });
    acknowledge({ ok: true, action: 'update', regionId: region.id, message: 'Studio' });
    controller.handleRegionActions('ArrowDown', 'ArrowDown');
    controller.handleRegionActions('ArrowLeft', 'ArrowLeft');
    expect(send).toHaveBeenLastCalledWith({ requestId: expect.any(String), type: 'region_update', regionId: region.id, field: 'startX', operation: 'previous', expectedRevision: expect.any(String) });
    expect(state.world.regions.get(region.id)).toEqual(region);
  });

  it('uses the projected numeric controls for typed region coordinates', () => {
    const { controller, state, send } = setup();
    state.world.upsert('regions', { id: 'region', name: 'Den', startZ: 0, endZ: 0, startX: 1, startY: 1, endX: 2, endY: 2 });
    editFirstRegion(controller);
    controller.handleRegionActions('ArrowDown', 'ArrowDown');
    controller.handleRegionActions('Enter', 'Enter');
    state.ui.nicknameInput = '0';
    controller.handleRegionEdit('Enter', 'Enter');
    expect(send.mock.lastCall![0]).toMatchObject({ type: 'region_update', field: 'startX', value: 0, expectedRevision: expect.any(String) });
  });

  it('edits the lower Z boundary through the region property menu', () => {
    const { acknowledge, controller, state, send, updateStatus } = setup();
    const region = { id: 'region', name: 'Den', startZ: 15, endZ: 15, startX: 1, startY: 1, endX: 2, endY: 2 };
    state.world.upsert('regions', region);
    editFirstRegion(controller);
    const index = state.world.regions.get(region.id)!.editor!.fields.findIndex(row => row.id === 'startZ');
    for (let i = 0; i < index; i++) controller.handleRegionActions('ArrowDown', 'ArrowDown');
    expect(updateStatus).toHaveBeenLastCalledWith('Start Z: 15');
    controller.handleRegionActions('Space', ' ');
    expect(updateStatus).toHaveBeenLastCalledWith(expect.stringContaining('Move the lower boundary while keeping the upper boundary fixed.'));
    controller.handleRegionActions('Enter', 'Enter');
    expect(state.ui.mode).toBe('worldBuilderRegionEdit');
    expect(state.ui.nicknameInput).toBe('15');
    state.ui.nicknameInput = '-25';
    updateStatus.mockClear();
    controller.handleRegionEdit('Enter', 'Enter');
    expect(send.mock.lastCall![0]).toMatchObject({ type: 'region_update', field: 'startZ', value: -25, expectedRevision: expect.any(String) });
    expect(state.ui.mode).toBe('worldBuilderRegionActions');
    state.world.upsert('regions', { ...region, startZ: -25, endZ: -25 });
    acknowledge({ ok: true, action: 'update', regionId: region.id, message: '-25' });
    expect(updateStatus.mock.calls).toEqual([['-25']]);
    controller.handleRegionActions('ArrowRight', 'ArrowRight');
    expect(send.mock.lastCall![0]).toMatchObject({ type: 'region_update', field: 'startZ', operation: 'next' });
    const previousRevision = state.world.regions.get(region.id)!.editor!.revision;
    state.world.upsert('regions', { ...region, startZ: -20, endZ: -20 });
    acknowledge({ ok: false, action: 'update', message: 'Region changed. Review and retry.' });
    expect(send.mock.lastCall![0]).toMatchObject({ expectedRevision: previousRevision });
    expect(updateStatus).toHaveBeenLastCalledWith('Region changed. Review and retry.');
    controller.handleRegionActions('Enter', 'Enter');
    expect(state.ui.nicknameInput).toBe('-20');
  });

  it('sends a relative operation at the live region edge bound', () => {
    const { controller, state, send } = setup();
    state.world.upsert('regions', { id: 'region', name: 'Den', startZ: 0, endZ: 0, startX: 2, startY: 1, endX: 2, endY: 2 });
    editFirstRegion(controller);
    controller.handleRegionActions('ArrowDown', 'ArrowDown');
    controller.handleRegionActions('ArrowRight', 'ArrowRight');
    expect(send.mock.lastCall![0]).toMatchObject({ type: 'region_update', field: 'startX', operation: 'next' });
    expect(send.mock.lastCall![0]).not.toHaveProperty('value');
  });

  it('uses confirmation for removal and detects a stale selected region', () => {
    const { controller, state, send, openConfirmation } = setup();
    const region: NamedRegion = { id: 'new', name: 'Studio', startZ: 0, endZ: 0, startX: 1, startY: 1, endX: 1, endY: 1 };
    state.world.upsert('regions', region);
    editFirstRegion(controller);
    controller.handleRegionActions('KeyD', 'd');
    controller.handleRegionActions('Enter', 'Enter');
    expect(openConfirmation).toHaveBeenCalledOnce();
    expect(send).not.toHaveBeenCalledWith(expect.objectContaining({ type: 'region_delete' }));
    state.world.remove('regions', region.id);
    openConfirmation.mock.calls[0][0].onConfirm();
    expect(state.ui.mode).toBe('worldBuilderRegionList');
    expect(send).not.toHaveBeenCalled();
  });

  it('lists every elevation and preserves focus across a rename and editor exit', () => {
    const { announceMenuEntry, controller, state, updateStatus } = setup();
    const lower: NamedRegion = { id: 'lower', name: 'Studio', startZ: -2, endZ: -2, startX: 1, startY: 1, endX: 1, endY: 1 };
    const upper: NamedRegion = { ...lower, id: 'upper', name: 'Gallery', startZ: 7, endZ: 7 };
    state.world.upsert('regions', upper);
    state.world.upsert('regions', lower);
    openRegionList(controller);
    controller.handleRegionList('ArrowDown', 'ArrowDown');
    expect(updateStatus).toHaveBeenLastCalledWith('Studio, 1, 1 to 1, 1, elevation -2');
    controller.handleRegionList('ArrowDown', 'ArrowDown');
    expect(updateStatus).toHaveBeenLastCalledWith('Gallery, 1, 1 to 1, 1, elevation 7');

    state.world.upsert('regions', { ...upper, name: 'Atrium', startZ: lower.startZ });
    controller.reconcileRegions();
    controller.handleRegionList('Enter', 'Enter');
    expect(announceMenuEntry).toHaveBeenLastCalledWith('Atrium', 'Name: Atrium');
    controller.handleRegionActions('Escape', 'Escape');
    expect(announceMenuEntry).toHaveBeenLastCalledWith('Regions', 'Atrium, 1, 1 to 1, 1, elevation -2 to 7');
  });

  it('returns to Add region after deleting the only region', () => {
    const { acknowledge, announceMenuEntry, controller, state, send, openConfirmation } = setup();
    const region: NamedRegion = { id: 'new', name: 'Studio', startZ: 0, endZ: 0, startX: 1, startY: 1, endX: 1, endY: 1 };
    state.world.upsert('regions', region);
    editFirstRegion(controller);
    controller.handleRegionActions('KeyD', 'd');
    controller.handleRegionActions('Enter', 'Enter');
    openConfirmation.mock.calls[0][0].onConfirm();
    expect(send).toHaveBeenLastCalledWith({ requestId: expect.any(String), type: 'region_delete', regionId: region.id, expectedRevision: expect.any(String) });

    state.world.remove('regions', region.id);
    controller.reconcileRegions();
    acknowledge({ ok: true, action: 'delete', regionId: region.id, message: 'Deleted Studio.' });
    expect(state.ui.mode).toBe('worldBuilderRegionList');
    expect(announceMenuEntry).toHaveBeenLastCalledWith('Regions', 'Add region');
  });
});

describe('server region descriptors', () => {
  it('uses server labels, help, and text limits through the global editor', () => {
    const { controller, state, announceMenuEntry, updateStatus, send } = setup();
    const name = state.session.builderCatalog.region.find((field) => field.id === 'name')!;
    Object.assign(name, { label: 'Area title', tooltip: 'Provided by the grid.', maxLength: 3 });
    state.world.upsert('regions', { id: 'region', name: 'Den', startZ: 0, endZ: 0, startX: 1, startY: 1, endX: 2, endY: 2 });
    editFirstRegion(controller);
    expect(announceMenuEntry).toHaveBeenLastCalledWith('Den', 'Area title: Den');
    controller.handleRegionActions('Space', ' ');
    expect(updateStatus).toHaveBeenLastCalledWith('Provided by the grid. Type: text. Max length: 3 characters. Editable.');
    controller.handleRegionActions('Enter', '');
    state.ui.nicknameInput = 'Long';
    controller.handleRegionEdit('Enter', '');
    expect(updateStatus).toHaveBeenLastCalledWith('Area title must contain 1 to 3 characters.');
    expect(send).not.toHaveBeenCalled();
  });

  it('navigates the server field order while preserving edge commands', () => {
    const { controller, state, announceMenuEntry, send } = setup();
    const fields = state.session.builderCatalog.region;
    const edge = fields.splice(fields.findIndex((field) => field.id === 'endY'), 1)[0];
    fields.unshift(edge);
    state.world.upsert('regions', { id: 'region', name: 'Den', startZ: 0, endZ: 0, startX: 1, startY: 1, endX: 2, endY: 2 });
    editFirstRegion(controller);
    expect(announceMenuEntry).toHaveBeenLastCalledWith('Den', 'End Y: 2');
    controller.handleRegionActions('ArrowRight', 'ArrowRight');
    expect(send).toHaveBeenLastCalledWith({ requestId: expect.any(String), type: 'region_update', regionId: 'region', field: 'endY', operation: 'next', expectedRevision: expect.any(String) });
  });

  it('reports unavailable definitions without opening an empty editor', () => {
    const { controller, state, updateStatus, send } = setup();
    delete state.session.builderCatalog.region;
    openRegionList(controller);
    expect(state.ui.mode).toBe('normal');
    expect(updateStatus).toHaveBeenLastCalledWith('Region builder definitions are unavailable. Reconnect to update them.');
    expect(send).not.toHaveBeenCalled();
  });
});

describe('region authoring sessions', () => {
  it('ignores a late add after leaving and a late reply from an older rename', () => {
    const { controller, state, send, updateStatus } = setup();
    openRegionList(controller);
    controller.handleRegionList('Enter', '');
    const add = send.mock.lastCall![0];
    controller.handleRegionList('Escape', '');
    updateStatus.mockClear();
    controller.handleRegionActionResult({ ok: true, action: 'add', requestId: add.requestId, regionId: 'region', message: 'Added' });
    expect(state.ui.mode).toBe('worldBuilder');
    expect(updateStatus).not.toHaveBeenCalled();
    state.world.upsert('regions', { id: 'region', name: 'Den', startZ: 0, endZ: 0, startX: 1, startY: 1, endX: 2, endY: 2 });
    editFirstRegion(controller);
    controller.handleRegionActions('Enter', '');
    state.ui.nicknameInput = 'Studio';
    controller.handleRegionEdit('Enter', '');
    const first = send.mock.lastCall![0];
    controller.handleRegionActions('Enter', '');
    state.ui.nicknameInput = 'Lounge';
    controller.handleRegionEdit('Enter', '');
    const second = send.mock.lastCall![0];
    state.world.upsert('regions', { ...state.world.regions.get('region')!, name: 'Lounge' });
    controller.handleRegionActionResult({ ok: true, action: 'update', requestId: second.requestId, regionId: 'region', message: 'Lounge' });
    updateStatus.mockClear();
    controller.handleRegionActionResult({ ok: false, action: 'update', requestId: first.requestId, message: 'Old failure' });
    expect(updateStatus).not.toHaveBeenCalled();
    expect(state.world.regions.get('region')!.name).toBe('Lounge');
  });
});

it('lists regions nearest first, in the order taken when World Builder opens', () => {
  const t = setup();
  const region = { startZ: 0, endZ: 0, startX: 1, startY: 1, endX: 2, endY: 2 };
  t.state.world.upsert('regions', { id: 'far', name: 'Alpha', ...region });
  t.state.world.upsert('regions', { id: 'near', name: 'Zeta', ...region });
  t.controller.open();
  const request = t.readouts.at(-1)!;
  expect(request.kind).toBe('landmarks');
  const entry = (id: string) => ({ id, label: id, x: 0, y: 0, z: 0, location: '', direction: '', carrying: '', description: id, landmark: 'region' });
  t.controller.handleReadoutResult({ type: 'world_readout_result', requestId: request.requestId, kind: 'landmarks',
    entries: [entry('near'), entry('far')], text: '', hasStructures: false });
  openRegionList(t.controller); t.controller.handleRegionList('ArrowDown', 'ArrowDown');
  t.controller.handleRegionList('Enter', 'Enter');
  expect(t.announceMenuEntry.mock.lastCall![0]).toBe('Zeta');
  setBuilderOrder([]);
});

it('keeps region identity across an in-place sorted list change before Enter', () => {
  const test = setup();
  test.state.world.upsert('regions', { id: 'room', name: 'Room', startZ: 0, endZ: 0, startX: 1, startY: 1, endX: 2, endY: 2 });
  openRegionList(test.controller); test.controller.handleRegionList('ArrowDown', 'ArrowDown');
  setBuilderOrder(['other']);
  test.state.world.upsert('regions', { ...test.state.world.regions.get('room')!, id: 'other', name: 'Other' });
  test.controller.handleRegionList('Enter', 'Enter');
  expect(test.announceMenuEntry.mock.lastCall![0]).toBe('Room');
  setBuilderOrder([]);
});

it('reconciles removed region properties before interpreting an adjustment', () => {
  const test = setup();
  test.state.world.upsert('regions', { id: 'room', name: 'Room', startZ: 0, endZ: 0, startX: 1, startY: 1, endX: 2, endY: 2 });
  editFirstRegion(test.controller);
  const fields = test.state.world.regions.get('room')!.editor!.fields;
  fields.splice(fields.findIndex(row => row.id === 'name'), 1);
  test.controller.handleRegionActions('ArrowRight', 'ArrowRight');
  expect(test.send.mock.lastCall![0]).toMatchObject({ field: 'startX', operation: 'next' });
});

it('keeps a stale region draft for informed retry against the current revision', () => {
  const t = setup(); t.state.world.upsert('regions', { id: 'room', name: 'Room', startZ: 0, endZ: 0, startX: 1, startY: 1, endX: 2, endY: 2 });
  editFirstRegion(t.controller); t.controller.handleRegionActions('Enter', 'Enter');
  t.state.ui.nicknameInput = 'My draft'; t.controller.handleRegionEdit('Enter', 'Enter');
  const requestId = t.send.mock.lastCall![0].requestId;
  t.state.world.upsert('regions', { ...t.state.world.regions.get('room')!, name: 'Current server name' });
  t.controller.handleRegionActionResult({ ok: false, action: 'update', requestId, message: 'Changed.' });
  expect(t.state.ui.mode).toBe('worldBuilderRegionEdit'); expect(t.state.ui.nicknameInput).toBe('My draft');
  expect(t.updateStatus).toHaveBeenLastCalledWith('Changed.');
  t.controller.handleRegionEdit('Enter', 'Enter');
  expect(t.send.mock.lastCall![0]).toMatchObject({ field: 'name', value: 'My draft', expectedRevision: t.state.world.regions.get('room')!.editor!.revision });
});

it('uses projected mobile constraints and preserves region field focus on cancel', () => {
  const t = setup(); t.state.world.upsert('regions', { id: 'room', name: 'Room', startZ: 0, endZ: 0, startX: 1, startY: 1, endX: 2, endY: 2 });
  editFirstRegion(t.controller); t.controller.handleRegionActions('ArrowDown', 'ArrowDown'); t.controller.handleRegionActions('Enter', 'Enter');
  expect(t.controller.getRegionTextEntry()).toMatchObject({ label: 'Start X', inputMode: 'text', maxLength: 64 });
  t.controller.handleRegionEdit('Escape', 'Escape'); expect(t.updateStatus).toHaveBeenLastCalledWith('Start X: 1');
  t.controller.handleRegionActions('Enter', 'Enter');
  const fields = t.state.world.regions.get('room')!.editor!.fields;
  fields.splice(fields.findIndex(row => row.id === 'startX'), 1);
  t.controller.handleRegionEdit('Enter', 'Enter');
  expect(t.send).not.toHaveBeenCalled(); expect(t.state.ui.mode).toBe('worldBuilderRegionActions');
  expect(t.updateStatus).toHaveBeenLastCalledWith('This property is no longer editable.');
});

it('rechecks changed region field limits and permission through the open editor', () => {
  const t = setup(); t.state.world.upsert('regions', { id: 'room', name: 'Room', startZ: 0, endZ: 0, startX: 1, startY: 1, endX: 2, endY: 2 });
  editFirstRegion(t.controller); t.controller.handleRegionActions('Enter', 'Enter'); t.state.ui.nicknameInput = 'Long draft';
  t.state.world.regions.get('room')!.editor!.fields.find(row => row.id === 'name')!.maxLength = 3;
  t.controller.handleRegionEdit('Enter', 'Enter');
  expect(t.updateStatus).toHaveBeenLastCalledWith('Name must contain 1 to 3 characters.'); expect(t.send).not.toHaveBeenCalled();
  t.state.session.builderCatalog.root = []; t.controller.handleRegionEdit('Enter', 'Enter');
  expect(t.state.ui.mode).toBe('normal'); expect(t.send).not.toHaveBeenCalled();
});

it('opens region environmental effects through the shared effect editor', () => {
  const test = setup();
  const region: NamedRegion = { id: 'effects-region', name: 'Studio', startZ: 0, endZ: 0, startX: 1, startY: 1, endX: 2, endY: 2 };
  test.state.world.upsert('regions', region);
  editFirstRegion(test.controller);
  const fields = test.state.world.regions.get(region.id)!.editor!.fields;
  for (let i = 0; i < fields.findIndex(field => field.valueType === 'effects'); i++) test.controller.handleRegionActions('ArrowDown', 'ArrowDown');
  test.controller.handleRegionActions('Enter', 'Enter');
  expect(test.openEnvironmentEffects).toHaveBeenCalledWith('region', region.id, expect.any(Function));
  expect(test.send).not.toHaveBeenCalled();
  const [, , returnFromEffects] = test.openEnvironmentEffects.mock.lastCall!;
  test.openEnvironmentEffects.mock.results.at(-1)!.value();
  returnFromEffects();
  expect(test.state.ui.mode).toBe('worldBuilderRegionActions');
  expect(test.announceMenuEntry).toHaveBeenLastCalledWith('Studio', 'Environmental effects: 0 effects');
});

it('closes only the owned region effects editor when builder access is revoked', () => {
  const t = setup();
  t.state.world.upsert('regions', { id: 'region', name: 'Studio', startZ: 0, endZ: 0, startX: 1, startY: 1, endX: 2, endY: 2 });
  editFirstRegion(t.controller);
  const fields = t.state.world.regions.get('region')!.editor!.fields;
  for (let i = 0; i < fields.findIndex(field => field.valueType === 'effects'); i++) t.controller.handleRegionActions('ArrowDown', 'ArrowDown');
  t.controller.handleRegionActions('Enter', 'Enter');
  const [, , lateReturn] = t.openEnvironmentEffects.mock.lastCall!;
  t.state.session.builderCatalog.root = [];
  t.controller.reconcileAccess();
  expect(t.stopEnvironmentEffects).toHaveBeenCalledOnce();
  expect(t.state.ui.mode).toBe('normal');
  lateReturn();
  expect(t.state.ui.mode).toBe('normal');
  expect(t.send).not.toHaveBeenCalled();
});

it('adjusts region environment priority using the accepted shared feedback', () => {
  const test = setup();
  const region: NamedRegion = { id: 'priority-region', name: 'Studio', startZ: 0, endZ: 0, startX: 1, startY: 1, endX: 2, endY: 2 };
  test.state.world.upsert('regions', region);
  editFirstRegion(test.controller);
  const fields = test.state.world.regions.get(region.id)!.editor!.fields;
  for (let i = 0; i < fields.findIndex(field => field.id === 'environmentPriority'); i++) test.controller.handleRegionActions('ArrowDown', 'ArrowDown');
  test.updateStatus.mockClear();
  test.controller.handleRegionActions('ArrowRight', 'ArrowRight');
  expect(test.send.mock.lastCall![0]).toMatchObject({ type: 'region_update', field: 'environmentPriority', operation: 'next', expectedRevision: expect.any(String) });
  expect(test.updateStatus).not.toHaveBeenCalled();
  test.state.world.upsert('regions', { ...region, environmentPriority: 1 });
  test.acknowledge({ ok: true, action: 'update', regionId: region.id, message: '1' });
  expect(test.updateStatus.mock.calls).toEqual([['1']]);
});
