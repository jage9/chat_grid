import { readFileSync } from 'node:fs';
import { setBuilderOrder } from './builderSort';
import { describe, expect, it, vi } from 'vitest';
import { createInitialState, type StructurePreset } from '../state/gameState';
import type { BuilderAuthoring, IncomingMessage, OutgoingMessage } from '../network/protocol';
import { createWorldBuilderController } from './worldBuilderController';
import { createOptionSelector } from './optionSelector';
import type { ProjectedBuilderField } from './builderFieldSession';
import access from './builderAccess.fixture';
import presentation from './builderPresentation.fixture.json';

const brick: StructurePreset = { id: 'brick', title: 'Brick', movementBlocked: true,
  soundTransmission: 0, occlusionLowpassHz: 800, contactSound: '/sounds/wall.ogg' };

function setup() {
  const state = createInitialState();
  state.session.builderCatalog.root = access.structure;
  state.session.serverCapabilities = ['builder_action_ids', 'builder_authoring'];
  state.session.builderCatalog.wall = JSON.parse(readFileSync(new URL('../../../server/app/builder_fields/wall.json', import.meta.url), 'utf8'));
  state.session.builderCatalog.wall.find((row) => row.id === 'type')!.options = [{ id: 'brick', label: 'Brick' }, { id: 'glass', label: 'Glass' }];
  state.world.upsert('structures', { ...brick, id: 'wall', preset: 'brick', startZ: 40, endZ: 40,
    startX: 4, startY: 5, length: 2, orientation: 'horizontal',
    listEntry: presentation.find((entry) => entry.kind === 'wall')!.listEntry });
  const send = vi.fn<(packet: OutgoingMessage) => void>();
  const status = vi.fn();
  const announce = vi.fn();
  const selector = createOptionSelector({ state: state.ui, announceMenuEntry: announce, updateStatus: status, blip: vi.fn(), cancel: vi.fn() });
  const choose = vi.fn(selector.open);
  const confirm = vi.fn();
  const editDoors = vi.fn();
  const runContextAction = vi.fn();
  const controller = createWorldBuilderController({ state, send, editDoors, runContextAction,
    updateStatus: status, announceMenuEntry: announce, blip: vi.fn(), confirm: vi.fn(), cancel: vi.fn(),
    applyTextInputEdit: vi.fn(), setReplaceTextOnNextType: vi.fn(), openOptionSelector: choose, closeOptionSelector: selector.close, openConfirmation: confirm });
  controller.setPresets([brick]);
  let revision = 0;
  function reply(ok = true, message = '', overrides: Partial<IncomingMessage & { type: 'builder_authoring_result' }> = {}) {
    const packet = send.mock.lastCall![0] as BuilderAuthoring;
    const wall = state.world.structures.get('wall')!;
    const values: Record<string, string | number> = { type: wall.preset, orientation: wall.orientation,
      setStart: wall.startX, setEnd: wall.startX + wall.length - 1, slide: wall.startY,
      soundTransmission: wall.soundTransmission, occlusionLowpassHz: wall.occlusionLowpassHz, contactSound: wall.contactSound };
    const fields: ProjectedBuilderField[] = state.session.builderCatalog.wall
      .filter((row) => row.context !== 'list' && row.context !== 'draft')
      .map((row) => ({ ...row, value: values[row.id],
        ...(row.id === 'setEnd' ? { displayValue: '5, 5, 40' } : {}),
        ...(row.id === 'slide' ? { label: 'Slide Y' } : {}),
        ...(row.id === 'setStart' ? { range: { min: 0, max: 5, step: 1 } } : {}) }));
    controller.handleAuthoringResult({ type: 'builder_authoring_result', requestId: packet.requestId,
      kind: 'wall', action: packet.action, ok, message, targetId: 'wall', revision: String(++revision),
      entity: { ...wall }, fields, ...overrides });
  }
  function openWall() {
    controller.open(); controller.handleRoot('Enter', 'Enter');
    controller.handleWallList('ArrowDown', 'ArrowDown'); controller.handleWallList('Enter', 'Enter');
    expect(send.mock.lastCall![0]).toMatchObject({ type: 'builder_authoring', action: 'inspect', targetId: 'wall' });
    reply(); send.mockClear();
  }
  openWall();
  return { controller, state, send, status, announce, choose, selector, confirm, reply, openWall, editDoors, runContextAction };
}

/** Arrow down the open wall's actions to the projected row `id`. */
function focusWallRow(test: ReturnType<typeof setup>, id: string): void {
  const rows = test.state.session.builderCatalog.wall
    .filter((row) => row.context !== 'list' && row.context !== 'draft' && row.section !== 'properties');
  const index = rows.findIndex((row) => row.id === id);
  expect(index).toBeGreaterThan(-1);
  for (let i = 0; i < index; i++) test.controller.handleWallActions('ArrowDown', 'ArrowDown');
}

it('shows an unfamiliar root row and echoes its server action', () => {
  const t = setup();
  const executor = { kind: 'interaction' as const, action: { id: 'report.pending', data: { region: 'north' } } };
  const row = { id: 'new-report', label: 'New report', tooltip: 'Read the new report.', executor };
  t.state.session.builderCatalog.root = [row];
  t.controller.open();
  expect(t.announce).toHaveBeenLastCalledWith('World Builder', 'New report');
  t.controller.handleRoot('Enter', 'Enter');
  expect(t.runContextAction).toHaveBeenCalledWith(row.id, executor, expect.any(Function));
});

it('gives feedback for an unfamiliar local root adapter', () => {
  const t = setup();
  const row = { id: 'new-editor', label: 'New editor', tooltip: '', executor: { kind: 'client' as const, adapter: 'builder.future' } };
  t.state.session.builderCatalog.root = [row];
  t.controller.open();
  t.controller.handleRoot('Enter', 'Enter');
  expect(t.status).toHaveBeenLastCalledWith('This World Builder action needs a newer web app.');
  expect(t.state.ui.mode).toBe('worldBuilder');
  expect(t.runContextAction).not.toHaveBeenCalled();
});

describe('wall field projections', () => {
  it('opens existing walls and leaves an empty wall list when the grid withdraws Add', () => {
    const t = setup();
    t.state.session.builderCatalog.wall = t.state.session.builderCatalog.wall.filter(row => row.context !== 'list');
    t.controller.open();
    t.controller.handleRoot('Enter', 'Enter');
    t.controller.handleWallList('Enter', 'Enter');
    expect(t.send.mock.lastCall![0]).toMatchObject({ action: 'inspect', targetId: 'wall' });

    t.state.world.remove('structures', 'wall');
    t.controller.handleWallActions('Escape', 'Escape');
    expect(t.announce).toHaveBeenLastCalledWith('Walls', 'No walls available.');
    t.controller.handleWallList('Escape', 'Escape');
    expect(t.state.ui.mode).toBe('worldBuilder');
  });

  it('keeps direct contact-sound entry when a sound-library picker is unavailable', () => {
    const t = setup(); focusWallRow(t, 'properties');
    t.controller.handleWallActions('Enter', 'Enter'); t.controller.handlePropertyList('ArrowDown', 'ArrowDown'); t.controller.handlePropertyList('ArrowDown', 'ArrowDown');
    t.controller.handlePropertyList('Enter', 'Enter'); t.state.ui.nicknameInput = '/sounds/contact.ogg'; t.controller.handlePropertyEdit('Enter', 'Enter');
    expect(t.send.mock.lastCall![0]).toMatchObject({ field: 'contactSound', value: '/sounds/contact.ogg', expectedRevision: '1' });
  });

  it('retains stale wall text for informed retry with the current revision', () => {
    const t = setup(); focusWallRow(t, 'properties');
    t.controller.handleWallActions('Enter', 'Enter'); t.controller.handlePropertyList('Enter', 'Enter');
    expect(t.controller.getWallTextEntry()).toMatchObject({ label: 'Sound transmission', maxLength: 64 });
    t.state.ui.nicknameInput = '0.35'; t.controller.handlePropertyEdit('Enter', 'Enter');
    t.state.world.upsert('structures', { ...t.state.world.structures.get('wall')!, soundTransmission: 0.5 }); t.reply(false, 'Changed.');
    expect(t.state.ui.mode).toBe('worldBuilderPropertyEdit'); expect(t.state.ui.nicknameInput).toBe('0.35');
    expect(t.status).toHaveBeenLastCalledWith('Changed.');
    t.controller.handlePropertyEdit('Enter', 'Enter');
    expect(t.send.mock.lastCall![0]).toMatchObject({ field: 'soundTransmission', value: 0.35, expectedRevision: '2' });
  });

  it('restores the selected wall field on cancel and retires removed projected fields', () => {
    const t = setup(); focusWallRow(t, 'properties');
    t.controller.handleWallActions('Enter', 'Enter'); t.controller.handlePropertyList('ArrowDown', 'ArrowDown');
    t.controller.handlePropertyList('Enter', 'Enter'); t.controller.handlePropertyEdit('Escape', 'Escape');
    expect(t.announce).toHaveBeenLastCalledWith('Wall properties', expect.stringContaining('Occlusion'));
    t.controller.handlePropertyList('Enter', 'Enter');
    t.state.session.builderCatalog.wall = t.state.session.builderCatalog.wall.filter(row => row.id !== 'occlusionLowpassHz');
    t.controller.reconcileWalls(); t.reply(); t.send.mockClear(); t.controller.handlePropertyEdit('Enter', 'Enter');
    expect(t.status).toHaveBeenLastCalledWith('This property is no longer editable.');
    expect(t.state.ui.mode).toBe('worldBuilderPropertyList'); expect(t.send).not.toHaveBeenCalled();
  });

  it('preserves wall identity through an in-place sort change before normal Enter', () => {
    const t = setup(); t.controller.handleWallActions('Escape', 'Escape');
    const wall = t.state.world.structures.get('wall')!;
    setBuilderOrder(['other']);
    t.state.world.upsert('structures', { ...wall, id: 'other', title: 'Other' });
    t.controller.handleWallList('Enter', 'Enter');
    expect(t.send.mock.lastCall![0]).toMatchObject({ action: 'inspect', targetId: 'wall' });
    setBuilderOrder([]);
  });

  it('keeps a type choice bound to the revision shown before a refresh', () => {
    const test = setup();
    test.controller.handleWallActions('Enter', 'Enter');
    const choice = test.choose.mock.lastCall![0];
    test.controller.reconcileWalls();
    test.reply();
    choice.onSelect('glass');
    expect(test.send.mock.lastCall![0]).toMatchObject({ field: 'type', value: 'glass', expectedRevision: '1' });
  });

  it('keeps typed property entry bound to the revision shown before a refresh', () => {
    const test = setup();
    focusWallRow(test, 'properties');
    test.controller.handleWallActions('Enter', 'Enter');
    test.controller.handlePropertyList('Enter', 'Enter');
    test.state.ui.nicknameInput = '0.35';
    test.controller.reconcileWalls();
    test.reply();
    test.controller.handlePropertyEdit('Enter', 'Enter');
    expect(test.send.mock.lastCall![0]).toMatchObject({ field: 'soundTransmission', value: 0.35, expectedRevision: '1' });
  });

  it('withdraws the open wall choice when the grid removes the category', () => {
    const test = setup();
    test.controller.handleWallActions('Enter', 'Enter');
    expect(test.state.ui.mode).toBe('optionSelect');
    test.state.session.builderCatalog.root = access.platformOnly;
    test.controller.reconcileAccess();
    expect(test.state.ui.mode).toBe('normal');
    test.selector.handleInput('Enter', 'Enter');
    expect(test.send).not.toHaveBeenCalled();
  });

  it('leaves a newer unrelated choice open when wall access changes', () => {
    const test = setup();
    test.controller.handleWallActions('Enter', 'Enter');
    const selected = vi.fn();
    test.selector.open({ title: 'Audio device', options: [{id: 'headphones', label: 'Headphones'}], onSelect: selected, onCancel: vi.fn() });
    test.state.session.builderCatalog.root = access.revoked;
    test.controller.reconcileAccess();
    expect(test.state.ui.mode).toBe('optionSelect');
    test.selector.handleInput('Enter', 'Enter');
    expect(selected).toHaveBeenCalledWith('headphones');
    expect(test.send).not.toHaveBeenCalled();
  });

  it('drops a late wall inspect after projected access is revoked', () => {
    const test = setup();
    test.controller.handleWallActions('Escape', 'Escape');
    test.controller.handleWallList('Enter', 'Enter');
    const pending = test.send.mock.lastCall![0] as BuilderAuthoring;
    test.state.session.builderCatalog.root = [];
    test.controller.reconcileAccess();
    expect(test.state.ui.mode).toBe('normal');
    expect(test.controller.handleAuthoringResult({ type: 'builder_authoring_result', requestId: pending.requestId,
      kind: 'wall', action: 'inspect', ok: true, message: '', targetId: 'wall', revision: 'late' })).toBe(false);
    expect(test.state.ui.mode).toBe('normal');
  });

  it('offers Inclines only when the grid projects the incline category', () => {
    const test = setup();
    test.state.session.serverCapabilities = [...test.state.session.serverCapabilities, 'incline_authoring'];
    test.state.session.builderCatalog.incline = [
      { id: 'add', label: 'Add incline', tooltip: 'Create stairs or a ramp.', context: 'list' },
      { id: 'name', label: 'Name', tooltip: 'Name this incline.', valueType: 'text', maxLength: 100 },
    ];
    test.controller.open();
    test.controller.handleRoot('KeyI', 'i');
    expect(test.status).toHaveBeenLastCalledWith('Inclines');
    test.controller.handleRoot('Enter', 'Enter');
    expect(test.state.ui.mode).toBe('worldBuilderInclineList');
    expect(test.announce).toHaveBeenLastCalledWith('Inclines', 'Add incline');
    test.controller.inclines.handleList('Escape', 'Escape');
    expect(test.state.ui.mode).toBe('worldBuilder');

    test.state.session.builderCatalog.root = access.structure.filter((entry) => entry.id !== 'incline');
    test.controller.open();
    test.status.mockClear();
    test.controller.handleRoot('KeyI', 'i');
    expect(test.status).not.toHaveBeenCalled();
  });

  it('re-sorts an open list from a fresh order after an edit, keeping the selected wall', () => {
    const t = setup(); t.controller.handleWallActions('Escape', 'Escape');
    const wall = t.state.world.structures.get('wall')!;
    const landmarks = (ids: string[]) => {
      const packet = t.send.mock.calls.map(call => call[0]).filter(sent => sent.type === 'world_readout').at(-1)!;
      expect(packet).toMatchObject({ kind: 'landmarks' });
      t.controller.handleReadoutResult({ type: 'world_readout_result', requestId: (packet as { requestId: string }).requestId,
        kind: 'landmarks', text: '', hasStructures: true,
        entries: ids.map(id => ({ id, label: id, x: 0, y: 0, z: 0, location: '', direction: '', carrying: '', description: id })) });
    };
    t.send.mockClear();
    // Another builder adds a wall: the order refreshes and the open list re-sorts around its selection.
    t.state.world.upsert('structures', { ...wall, id: 'other', title: 'Other' });
    t.controller.reconcileWalls();
    t.controller.noteWorldChange('structure_upsert');
    landmarks(['wall', 'other']);
    // Without reopening, the list now has the new wall after the selected one.
    t.controller.handleWallList('ArrowDown', 'ArrowDown');
    t.controller.handleWallList('Enter', 'Enter');
    expect(t.send.mock.lastCall![0]).toMatchObject({ action: 'inspect', targetId: 'other' });
    setBuilderOrder([]);
  });

  it('refreshes the order for an elevator only when its stops change', () => {
    const t = setup(); t.send.mockClear();
    const car = { id: 'car', stops: [{ id: 'a', z: 0 }] };
    t.controller.noteWorldChange('elevator_upsert', car);
    t.controller.noteWorldChange('elevator_upsert', { ...car });
    expect(t.send.mock.calls.filter(call => call[0].type === 'world_readout')).toHaveLength(1);
    t.controller.noteWorldChange('elevator_upsert', { ...car, stops: [{ id: 'a', z: 40 }] });
    t.controller.noteWorldChange('broadcast_position');
    expect(t.send.mock.calls.filter(call => call[0].type === 'world_readout')).toHaveLength(2);
  });

  it('opens a landmark in its own editor after rechecking access and existence', () => {
    const t = setup(); t.controller.handleWallActions('Escape', 'Escape'); t.send.mockClear();
    t.state.ui.mode = 'listLandmarks';
    // Gone since the list was read: nothing opens, and no Add is chosen in its place.
    expect(t.controller.editLandmark('wall', 'gone')).toBe('missing');
    expect(t.send).not.toHaveBeenCalled();
    expect(t.state.ui.mode).toBe('listLandmarks');
    // Platforms need access this builder lacks.
    expect(t.controller.editLandmark('platform', 'main')).toBe('denied');
    expect(t.controller.editLandmark('wall', 'wall')).toBe('opened');
    const sent = t.send.mock.calls.map(call => call[0]);
    expect(sent).toContainEqual(expect.objectContaining({ type: 'world_readout', kind: 'landmarks' }));
    expect(sent.at(-1)).toMatchObject({ type: 'builder_authoring', action: 'inspect', targetId: 'wall' });
    t.reply();
    expect(t.state.ui.mode).toBe('worldBuilderWallActions');
  });

  it('opens a door landmark straight into the door settings on its wall', () => {
    const t = setup(); t.controller.handleWallActions('Escape', 'Escape');
    const wall = t.state.world.structures.get('wall')!;
    t.state.world.upsert('structures', { ...wall, doors: [{ id: 'front', offset: 1, z: 40, title: 'Front door', isOpen: false, isLocked: false,
      unlockMode: 'none', keypadSides: 'both', pinRequiredFor: 'unlock', unlockTimeoutSeconds: 10, hasPin: false, revision: 0 }] });
    expect(t.controller.editLandmark('door', 'back', 'wall')).toBe('missing');
    expect(t.controller.editLandmark('door', 'front', 'wall')).toBe('opened');
    expect(t.editDoors).toHaveBeenCalledWith(expect.objectContaining({ id: 'wall' }), expect.any(Function), 'front');
  });

  it('keeps Add wall first, lists every elevation, and preserves list focus', () => {
    const test = setup();
    test.controller.handleWallActions('Escape', 'Escape');
    expect(test.announce).toHaveBeenLastCalledWith('Walls', expect.stringContaining('elevation 40'));
    test.controller.handleWallList('ArrowUp', 'ArrowUp');
    expect(test.status).toHaveBeenLastCalledWith('Add wall');
    test.controller.handleWallList('Enter', 'Enter');
    test.controller.handlePreset('Escape', 'Escape');
    expect(test.announce).toHaveBeenLastCalledWith('Walls', 'Add wall');
  });

  it('reads server geometry displays and current limits through global help', () => {
    const test = setup();
    test.controller.handleWallActions('ArrowDown', 'ArrowDown');
    test.controller.handleWallActions('ArrowDown', 'ArrowDown');
    test.controller.handleWallActions('Space', ' ');
    expect(test.status).toHaveBeenLastCalledWith(expect.stringContaining('first occupied wall edge'));
    test.controller.handleWallActions('ArrowDown', 'ArrowDown');
    expect(test.status).toHaveBeenLastCalledWith('Set end edge: 5, 5, 40');
    expect(test.send).not.toHaveBeenCalled();
  });

  it('uses semantic edits and server-confirmed values without altering the world locally', () => {
    const test = setup();
    test.status.mockClear();
    test.controller.handleWallActions('ArrowRight', 'ArrowRight');
    expect(test.send.mock.lastCall![0]).toMatchObject({ type: 'builder_authoring', action: 'set',
      kind: 'wall', targetId: 'wall', expectedRevision: '1', field: 'type', operation: 'next' });
    expect(test.state.world.structures.get('wall')!.preset).toBe('brick');
    expect(test.status).not.toHaveBeenCalled();
    test.state.world.upsert('structures', { ...test.state.world.structures.get('wall')!, preset: 'glass' });
    test.reply();
    expect(test.status.mock.calls).toEqual([['Glass']]);
    test.controller.handleWallActions('Enter', 'Enter');
    expect(test.choose.mock.lastCall![0]).toMatchObject({ selectedId: 'glass' });
  });

  it('queues acoustic arrows against the last accepted value and preserves canonical values on rejection', () => {
    const test = setup();
    focusWallRow(test, 'properties');
    test.controller.handleWallActions('Enter', 'Enter');
    test.controller.handlePropertyList('Space', ' ');
    expect(test.status).toHaveBeenLastCalledWith(expect.stringContaining('Range: 0 to 1 step 0.05.'));
    test.status.mockClear();
    test.controller.handlePropertyList('ArrowRight', 'ArrowRight');
    test.controller.handlePropertyList('ArrowRight', 'ArrowRight');
    expect(test.send).toHaveBeenCalledTimes(1);
    test.state.world.upsert('structures', { ...test.state.world.structures.get('wall')!, soundTransmission: 0.05 });
    test.reply();
    expect(test.send.mock.lastCall![0]).toMatchObject({ field: 'soundTransmission', operation: 'next', expectedRevision: '2' });
    test.reply(false, 'Wall changed.');
    expect(test.status).toHaveBeenLastCalledWith('Wall changed.');
    expect(test.state.world.structures.get('wall')!.soundTransmission).toBe(0.05);
  });

  it('ignores a field reply after leaving its editor and keeps deletion confirmation', () => {
    const test = setup();
    test.controller.handleWallActions('ArrowRight', 'ArrowRight');
    const pending = test.send.mock.lastCall![0] as BuilderAuthoring;
    test.controller.handleWallActions('Escape', 'Escape');
    test.status.mockClear();
    expect(test.controller.handleAuthoringResult({ type: 'builder_authoring_result', requestId: pending.requestId,
      kind: 'wall', action: 'set', ok: false, message: 'Late failure' })).toBe(false);
    expect(test.status).not.toHaveBeenCalled();
    test.openWall();
    focusWallRow(test, 'delete');
    test.controller.handleWallActions('Enter', 'Enter');
    expect(test.confirm.mock.lastCall![0].prompt).toContain('Delete');
  });
});
