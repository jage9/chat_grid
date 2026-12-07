import { readFileSync } from 'node:fs';
import { describe, expect, it, vi } from 'vitest';
import { createInitialState } from '../state/gameState';
import { createPlatformBuilderController } from './platformBuilderController';
import { projectFixture } from './rectangleProjection.fixture';
import { parseCoordinate } from './coordinateControls';

import { builderFieldsSchema } from '../state/builderCatalog';
import access from './builderAccess.fixture.json';

function setup() {
  const state = createInitialState();
  state.session.builderCatalog.root = access.platformOnly;
  const fixture = new URL('../../../server/app/builder_fields/platform.json', import.meta.url);
  state.session.builderCatalog.platform = builderFieldsSchema.parse(JSON.parse(readFileSync(fixture, 'utf8')));
  state.session.builderCatalog.platform.find((row) => row.id === 'footstepSet')!.options = [
    { id: 'default', label: 'Default' }, { id: 'wood', label: 'Wood' },
  ];
  state.player.applyPosition({ ...state.player.snapshot, x: 0 });
  state.player.applyPosition({ ...state.player.snapshot, y: 0 });
  const platform = { id: 'ground', name: 'Ground', startX: 0, startY: 0, endX: 40, endY: 40, z: 0 };
  const put = state.world.upsert.bind(state.world);
  vi.spyOn(state.world, 'upsert').mockImplementation((kind, value) => put(kind, kind === 'platforms' ? projectFixture(value as import('../state/platformGeometry').Platform, state.session.builderCatalog, 'platform') : value));
  state.world.upsert('platforms', platform);
  const send = vi.fn();
  const updateStatus = vi.fn();
  const back = vi.fn();
  const openConfirmation = vi.fn();
  const openOptionSelector = vi.fn();
  const closeOptionSelector = vi.fn(() => true);
  const cancel = vi.fn();
  const stopEnvironmentEffects = vi.fn();
  const openEnvironmentEffects = vi.fn((_target: string, _id: string, _back: () => void) => {
    let active = true;
    state.ui.mode = 'effectSelect';
    return Object.assign(() => { if (active) { active = false; stopEnvironmentEffects(); } },
      { isActive: () => active && state.ui.mode === 'effectSelect' });
  });
  const controller = createPlatformBuilderController({
    state, send, updateStatus, openEnvironmentEffects, announceMenuEntry: vi.fn(),
    blip: vi.fn(), confirm: vi.fn(), cancel, applyTextInputEdit: vi.fn(),
    setReplaceTextOnNextType: vi.fn(), openOptionSelector, closeOptionSelector, openConfirmation,
  }, back);
  function replyDraft() {
    expect(send.mock.lastCall![0].type).toBe('platform_new');
    const draft = { name: 'Platform', startX: 0, startY: 0, endX: 0, endY: 0, z: 0, footstepSet: 'default', teleportable: true, travelTimeMs: 200 };
    const fields = state.session.builderCatalog.platform.filter(row => row.context !== 'list' && row.context !== 'existing');
    controller.handleActionResult({ ok: true, requestId: send.mock.lastCall![0].requestId, message: '', draft, fields });
    send.mockClear();
  }
  return { controller, state, send, updateStatus, back, openConfirmation, openOptionSelector, closeOptionSelector, cancel, replyDraft, openEnvironmentEffects, stopEnvironmentEffects };
}

describe('platform coordinate editing', () => {
  it('edits travel time through the projected range and waits for the accepted value', () => {
    const test = setup();
    test.controller.openList();
    test.controller.handleList('ArrowDown', 'ArrowDown');
    test.controller.handleList('Enter', 'Enter');
    for (let i = 0; i < 8; i++) test.controller.handleActions('ArrowDown', 'ArrowDown');
    test.controller.handleActions('Space', ' ');
    expect(test.updateStatus.mock.lastCall?.[0]).toContain('Range: 100 to 1000 step 1.');
    test.updateStatus.mockClear();
    test.controller.handleActions('ArrowRight', 'ArrowRight');
    expect(test.send.mock.lastCall?.[0]).toMatchObject({ type: 'platform_update', field: 'travelTimeMs', operation: 'next', expectedRevision: expect.any(String) });
    expect(test.updateStatus).not.toHaveBeenCalled();
    test.state.world.upsert('platforms', { ...test.state.world.platforms.get('ground')!, travelTimeMs: 201 });
    test.controller.handleActionResult({ ok: true, requestId: test.send.mock.lastCall![0].requestId, platformId: 'ground', message: '201' });
    expect(test.updateStatus).toHaveBeenLastCalledWith('201');
  });

  it('edits newly projected booleans and text by metadata rather than field names', () => {
    const test = setup();
    test.controller.openList();
    test.controller.handleList('ArrowDown', 'ArrowDown');
    test.controller.handleList('Enter', 'Enter');
    const platform = test.state.world.platforms.get('ground')!;
    platform.editor!.fields.unshift(
      { id: 'futureToggle', label: 'Future toggle', tooltip: '', valueType: 'boolean', value: true },
      { id: 'caption', label: 'Caption', tooltip: '', valueType: 'text', maxLength: 50, value: 'Old caption' },
    );
    test.controller.handleActions('ArrowUp', 'ArrowUp');
    test.controller.handleActions('ArrowUp', 'ArrowUp');
    test.controller.handleActions('Enter', 'Enter');
    expect(test.send.mock.lastCall![0]).toMatchObject({ field: 'futureToggle', operation: 'next' });
    test.controller.handleActionResult({ ok: true, requestId: test.send.mock.lastCall![0].requestId, message: '', platformId: 'ground' });
    test.controller.handleActions('ArrowDown', 'ArrowDown');
    test.controller.handleActions('Enter', 'Enter');
    expect(test.state.ui.nicknameInput).toBe('Old caption');
    test.state.ui.nicknameInput = 'A bridge caption';
    test.controller.handleEdit('Enter', 'Enter');
    expect(test.send.mock.lastCall![0]).toMatchObject({ field: 'caption', value: 'A bridge caption' });
  });

  it('uses shared footstep choices and announces only the accepted sound set', () => {
    const { controller, state, send, updateStatus, openOptionSelector } = setup();
    controller.openList();
    controller.handleList('ArrowDown', 'ArrowDown');
    controller.handleList('Enter', 'Enter');
    for (let i = 0; i < 6; i++) controller.handleActions('ArrowDown', 'ArrowDown');
    expect(updateStatus).toHaveBeenLastCalledWith('Footsteps: Default');
    controller.handleActions('Space', ' ');
    expect(updateStatus.mock.lastCall?.[0]).toContain('Choose the footstep sounds');
    updateStatus.mockClear();
    controller.handleActions('ArrowRight', 'ArrowRight');
    expect(send.mock.lastCall?.[0]).toMatchObject({ type: 'platform_update', field: 'footstepSet', operation: 'next', expectedRevision: expect.any(String) });
    expect(updateStatus).not.toHaveBeenCalled();
    state.world.upsert('platforms', { ...state.world.platforms.get('ground')!, footstepSet: 'wood' });
    controller.handleActionResult({ ok: true, requestId: send.mock.lastCall![0].requestId, platformId: 'ground', message: 'Wood' });
    expect(updateStatus).toHaveBeenLastCalledWith('Wood');
    controller.handleActions('Enter', 'Enter');
    const selector = openOptionSelector.mock.lastCall![0];
    expect(selector).toMatchObject({ title: 'Footsteps', selectedId: 'wood' });
    expect(selector.options).toEqual([{ id: 'default', label: 'Default' }, { id: 'wood', label: 'Wood' }]);
    selector.onSelect('default');
    expect(send.mock.lastCall?.[0]).toMatchObject({ type: 'platform_update', field: 'footstepSet', value: 'default', expectedRevision: expect.any(String) });
    expect(state.ui.mode).toBe('worldBuilderPlatformActions');
  });

  it('keeps a new island in a draft until explicitly created and accepts signed coordinates', () => {
    const { controller, state, send, updateStatus, replyDraft } = setup();
    controller.openList();
    controller.handleList('Enter', 'Enter');
    replyDraft();
    controller.handleActions('ArrowDown', 'ArrowDown');
    controller.handleActions('Enter', 'Enter');
    expect(controller.getTextEntry()).toMatchObject({ label: 'Start X', inputMode: 'text', maxLength: 64 });
    state.ui.nicknameInput = '-100';
    controller.handleEdit('Enter', 'Enter');
    expect(state.ui.mode).toBe('worldBuilderPlatformActions');
    expect(updateStatus).toHaveBeenLastCalledWith('-100');
    expect(send).not.toHaveBeenCalled();
    for (let i = 0; i < 9; i++) controller.handleActions('ArrowDown', 'ArrowDown');
    controller.handleActions('Enter', 'Enter');
    expect(send).toHaveBeenCalledWith(expect.objectContaining({ type: 'platform_add', name: 'Platform', startX: -100, startY: 0, endX: 0, endY: 0, z: 0, teleportable: true }));
  });

  it('announces shared help, only confirmed values, and server rejections', () => {
    const { controller, state, send, updateStatus } = setup();
    controller.openList();
    controller.handleList('ArrowDown', 'ArrowDown');
    controller.handleList('Enter', 'Enter');
    controller.handleActions('ArrowDown', 'ArrowDown');
    controller.handleActions('Space', ' ');
    expect(updateStatus.mock.lastCall?.[0]).toContain('Range: -1000000 to 1000000 step 1.');
    updateStatus.mockClear();
    controller.handleActions('ArrowLeft', 'ArrowLeft');
    expect(send).toHaveBeenCalledWith(expect.objectContaining({ type: 'platform_update', platformId: 'ground', field: 'startX', operation: 'previous', expectedRevision: expect.any(String) }));
    expect(updateStatus).not.toHaveBeenCalled();
    state.world.upsert('platforms', { ...state.world.platforms.get('ground')!, startX: -1 });
    controller.handleActionResult({ ok: true, requestId: send.mock.lastCall![0].requestId, platformId: 'ground', message: '-1' });
    expect(updateStatus).toHaveBeenLastCalledWith('-1');
    controller.handleActions('ArrowRight', 'ArrowRight');
    controller.handleActionResult({ ok: false, requestId: send.mock.lastCall![0].requestId, message: 'Platform overlaps Bridge.' });
    expect(updateStatus).toHaveBeenLastCalledWith('Platform overlaps Bridge.');
  });

  it('sends a relative arrow intent at the projected platform coordinate bound', () => {
    const { controller, state, send } = setup();
    state.world.upsert('platforms', { ...state.world.platforms.get('ground')!, startX: 1000000, endX: 1000000 });
    controller.openList(); controller.handleList('ArrowDown', 'ArrowDown'); controller.handleList('Enter', 'Enter');
    controller.handleActions('ArrowDown', 'ArrowDown');
    controller.handleActions('ArrowRight', 'ArrowRight');
    expect(send.mock.lastCall![0]).toMatchObject({ type: 'platform_update', field: 'startX', operation: 'next' });
    expect(send.mock.lastCall![0]).not.toHaveProperty('value');
  });

  it('edits teleportable with shared boolean help, Enter, and confirmed value echo', () => {
    const { controller, state, send, updateStatus } = setup();
    controller.openList();
    controller.handleList('ArrowDown', 'ArrowDown');
    controller.handleList('Enter', 'Enter');
    for (let i = 0; i < 7; i++) controller.handleActions('ArrowDown', 'ArrowDown');
    expect(updateStatus).toHaveBeenLastCalledWith('Teleportable: on');
    controller.handleActions('Space', ' ');
    expect(updateStatus.mock.lastCall?.[0]).toContain('Allow players and item teleporters to choose destinations on this platform.');
    updateStatus.mockClear();
    controller.handleActions('Enter', 'Enter');
    expect(send.mock.lastCall?.[0]).toMatchObject({ type: 'platform_update', platformId: 'ground', field: 'teleportable', operation: 'next', expectedRevision: expect.any(String) });
    expect(updateStatus).not.toHaveBeenCalled();
    state.world.upsert('platforms', { ...state.world.platforms.get('ground')!, teleportable: false });
    controller.handleActionResult({ ok: true, requestId: send.mock.lastCall![0].requestId, platformId: 'ground', message: 'off' });
    expect(updateStatus).toHaveBeenLastCalledWith('off');
  });

  it('defaults new drafts to teleportable and persists an explicit false choice', () => {
    const { controller, send, replyDraft } = setup();
    controller.openList();
    controller.handleList('Enter', 'Enter');
    replyDraft();
    for (let i = 0; i < 7; i++) controller.handleActions('ArrowDown', 'ArrowDown');
    controller.handleActions('ArrowLeft', 'ArrowLeft');
    controller.handleActions('ArrowDown', 'ArrowDown');
    controller.handleActions('ArrowDown', 'ArrowDown');
    controller.handleActions('ArrowDown', 'ArrowDown');
    controller.handleActions('Enter', 'Enter');
    expect(send.mock.lastCall?.[0]).toMatchObject({ type: 'platform_add', teleportable: false });
  });

  it('rejects incomplete, fractional and excessive coordinates before sending', () => {
    for (const value of ['', '-', '1.5', '1000001', '1e3']) expect(parseCoordinate('Start X', value).ok).toBe(false);
    expect(parseCoordinate('Start X', '-1000000')).toEqual({ ok: true, value: -1000000 });
    const { controller, state, send, replyDraft } = setup();
    controller.openList();
    controller.handleList('Enter', 'Enter');
    replyDraft();
    controller.handleActions('ArrowDown', 'ArrowDown');
    controller.handleActions('Enter', 'Enter');
    state.ui.nicknameInput = '';
    controller.handleEdit('Enter', 'Enter');
    expect(state.ui.mode).toBe('worldBuilderPlatformEdit');
    expect(send).not.toHaveBeenCalled();
  });

  it('uses shared confirmation before deleting an existing platform', () => {
    const { controller, send, openConfirmation } = setup();
    controller.openList();
    controller.handleList('ArrowDown', 'ArrowDown');
    controller.handleList('Enter', 'Enter');
    for (let i = 0; i < 11; i++) controller.handleActions('ArrowDown', 'ArrowDown');
    controller.handleActions('Enter', 'Enter');
    expect(send).not.toHaveBeenCalled();
    expect(openConfirmation).toHaveBeenCalledWith(expect.objectContaining({
      prompt: 'Delete Ground? People on it move to 0, 0, 0, or the lowest corner of the first remaining platform.',
    }));
    openConfirmation.mock.calls[0][0].onConfirm();
    expect(send).toHaveBeenCalledWith(expect.objectContaining({ type: 'platform_delete', platformId: 'ground' }));
  });

  it('ignores an abandoned create response after Escape and a newer editor session', () => {
    const { controller, state, send, updateStatus } = setup();
    controller.openList();
    controller.handleList('Enter', 'Enter');
    for (let i = 0; i < 8; i++) controller.handleActions('ArrowDown', 'ArrowDown');
    controller.handleActions('Enter', 'Enter');
    const oldRequestId = send.mock.lastCall![0].requestId;
    controller.handleActions('Escape', 'Escape');
    controller.handleList('ArrowDown', 'ArrowDown');
    controller.handleList('Enter', 'Enter');
    controller.handleActions('Enter', 'Enter');
    state.ui.nicknameInput = 'Studio';
    controller.handleEdit('Enter', 'Enter');
    const newRequestId = send.mock.lastCall![0].requestId;
    expect(newRequestId).not.toBe(oldRequestId);
    updateStatus.mockClear();
    controller.handleActionResult({ ok: true, requestId: oldRequestId, platformId: 'island', message: 'Created.' });
    expect(state.ui.mode).toBe('worldBuilderPlatformActions');
    expect(updateStatus).not.toHaveBeenCalled();
    state.world.upsert('platforms', { ...state.world.platforms.get('ground')!, name: 'Studio' });
    controller.handleActionResult({ ok: true, requestId: newRequestId, platformId: 'ground', message: 'Studio' });
    expect(updateStatus).toHaveBeenLastCalledWith('Studio');
  });

  it('clears rejected and reset mutations so the next session can edit', () => {
    const { controller, state, send, updateStatus } = setup();
    const openExisting = () => {
      controller.openList();
      controller.handleList('ArrowDown', 'ArrowDown');
      controller.handleList('Enter', 'Enter');
      controller.handleActions('ArrowDown', 'ArrowDown');
    };
    openExisting();
    controller.handleActions('ArrowRight', 'ArrowRight');
    const rejected = send.mock.lastCall![0].requestId;
    controller.handleActionResult({ ok: false, requestId: rejected, message: 'Player would lose support.' });
    expect(updateStatus).toHaveBeenLastCalledWith('Player would lose support.');
    controller.handleActions('ArrowLeft', 'ArrowLeft');
    const beforeReset = send.mock.lastCall![0].requestId;
    controller.reset();
    state.ui.mode = 'normal';
    openExisting();
    controller.handleActions('ArrowLeft', 'ArrowLeft');
    const afterReset = send.mock.lastCall![0].requestId;
    controller.handleActionResult({ ok: false, requestId: beforeReset, message: 'Old response.' });
    state.world.upsert('platforms', { ...state.world.platforms.get('ground')!, startX: -1 });
    controller.handleActionResult({ ok: true, requestId: afterReset, platformId: 'ground', message: '-1' });
    expect(updateStatus).toHaveBeenLastCalledWith('-1');
  });

  it('reads normalized bounds when an entered corner swaps the two edges', () => {
    const { controller, state, send, updateStatus } = setup();
    controller.openList();
    controller.handleList('ArrowDown', 'ArrowDown');
    controller.handleList('Enter', 'Enter');
    controller.handleActions('ArrowDown', 'ArrowDown');
    controller.handleActions('Enter', 'Enter');
    state.ui.nicknameInput = '100';
    controller.handleEdit('Enter', 'Enter');
    state.world.upsert('platforms', { ...state.world.platforms.get('ground')!, startX: 40, endX: 100 });
    controller.handleActionResult({ ok: true, requestId: send.mock.lastCall![0].requestId, platformId: 'ground', message: '40 to 100' });
    expect(updateStatus).toHaveBeenLastCalledWith('40 to 100');
  });

  it('reconciles a selected platform removed by another builder', () => {
    const { controller, state, updateStatus, replyDraft } = setup();
    controller.openList();
    controller.handleList('ArrowDown', 'ArrowDown');
    controller.handleList('Enter', 'Enter');
    controller.handleActions('Enter', 'Enter');
    state.world.remove('platforms', 'ground');
    controller.reconcileWorld();
    expect(state.ui.mode).toBe('worldBuilderPlatformList');
    expect(updateStatus).toHaveBeenLastCalledWith('Platform no longer exists.');
    controller.handleList('Enter', 'Enter');
    replyDraft();
    expect(state.ui.mode).toBe('worldBuilderPlatformActions');
  });

  it('preserves three quick adjustment presses using each authoritative result', () => {
    const { controller, state, send, updateStatus } = setup();
    controller.openList();
    controller.handleList('ArrowDown', 'ArrowDown');
    controller.handleList('Enter', 'Enter');
    controller.handleActions('ArrowDown', 'ArrowDown');
    for (let i = 0; i < 3; i++) controller.handleActions('ArrowLeft', 'ArrowLeft');
    expect(send).toHaveBeenCalledTimes(1);
    for (let value = -1; value >= -3; value--) {
      expect(send.mock.lastCall![0]).toMatchObject({ field: 'startX', operation: 'previous' });
      state.world.upsert('platforms', { ...state.world.platforms.get('ground')!, startX: value });
      controller.handleActionResult({ ok: true, requestId: send.mock.lastCall![0].requestId, platformId: 'ground', message: String(value) });
    }
    expect(send).toHaveBeenCalledTimes(3);
    expect(updateStatus).toHaveBeenLastCalledWith('-3');
  });

  it('discards queued adjustment presses on rejection', () => {
    const { controller, send } = setup();
    controller.openList();
    controller.handleList('ArrowDown', 'ArrowDown');
    controller.handleList('Enter', 'Enter');
    controller.handleActions('ArrowDown', 'ArrowDown');
    controller.handleActions('ArrowLeft', 'ArrowLeft');
    controller.handleActions('ArrowLeft', 'ArrowLeft');
    controller.handleActionResult({ ok: false, requestId: send.mock.lastCall![0].requestId, message: 'Would strand an item.' });
    expect(send).toHaveBeenCalledTimes(1);
    controller.handleActions('ArrowLeft', 'ArrowLeft');
    expect(send).toHaveBeenCalledTimes(2);
  });

  it('preserves adjustment order across rows and only speaks the selected property', () => {
    const { controller, state, send, updateStatus } = setup();
    controller.openList();
    controller.handleList('ArrowDown', 'ArrowDown');
    controller.handleList('Enter', 'Enter');
    controller.handleActions('ArrowDown', 'ArrowDown');
    controller.handleActions('ArrowLeft', 'ArrowLeft');
    controller.handleActions('ArrowLeft', 'ArrowLeft');
    controller.handleActions('ArrowDown', 'ArrowDown');
    controller.handleActions('ArrowLeft', 'ArrowLeft');
    controller.handleActions('ArrowLeft', 'ArrowLeft');
    updateStatus.mockClear();

    for (const [property, value] of [['startX', -1], ['startX', -2], ['startY', -1], ['startY', -2]] as const) {
      expect(send.mock.lastCall![0]).toMatchObject({ field: property, operation: 'previous' });
      state.world.upsert('platforms', { ...state.world.platforms.get('ground')!, [property]: value });
      controller.handleActionResult({ ok: true, requestId: send.mock.lastCall![0].requestId, platformId: 'ground', message: String(value) });
    }

    expect(send).toHaveBeenCalledTimes(4);
    expect(updateStatus.mock.calls).toEqual([['-1'], ['-2']]);
  });

  it('drops the rejected property steps and continues edits to other properties', () => {
    const { controller, state, send, updateStatus } = setup();
    controller.openList();
    controller.handleList('ArrowDown', 'ArrowDown');
    controller.handleList('Enter', 'Enter');
    controller.handleActions('ArrowDown', 'ArrowDown');
    controller.handleActions('ArrowLeft', 'ArrowLeft');
    controller.handleActions('ArrowLeft', 'ArrowLeft');
    controller.handleActions('ArrowDown', 'ArrowDown');
    controller.handleActions('ArrowLeft', 'ArrowLeft');
    controller.handleActions('ArrowUp', 'ArrowUp');
    controller.handleActions('ArrowLeft', 'ArrowLeft');
    controller.handleActions('ArrowDown', 'ArrowDown');

    controller.handleActionResult({ ok: false, requestId: send.mock.lastCall![0].requestId, message: 'Would strand an item.' });
    expect(updateStatus).toHaveBeenLastCalledWith('Would strand an item.');
    expect(send).toHaveBeenCalledTimes(2);
    expect(send.mock.lastCall![0]).toMatchObject({ field: 'startY', operation: 'previous' });
    state.world.upsert('platforms', { ...state.world.platforms.get('ground')!, startY: -1 });
    controller.handleActionResult({ ok: true, requestId: send.mock.lastCall![0].requestId, platformId: 'ground', message: '-1' });
    expect(send).toHaveBeenCalledTimes(2);
    expect(updateStatus).toHaveBeenLastCalledWith('-1');
  });

  it('sends queued boundary intents for server rejection and continues other rows', () => {
    const { controller, state, send, cancel } = setup();
    state.world.upsert('platforms', { ...state.world.platforms.get('ground')!, startX: -999999 });
    controller.openList();
    controller.handleList('ArrowDown', 'ArrowDown');
    controller.handleList('Enter', 'Enter');
    controller.handleActions('ArrowDown', 'ArrowDown');
    controller.handleActions('ArrowLeft', 'ArrowLeft');
    controller.handleActions('ArrowLeft', 'ArrowLeft');
    controller.handleActions('ArrowDown', 'ArrowDown');
    controller.handleActions('ArrowLeft', 'ArrowLeft');

    state.world.upsert('platforms', { ...state.world.platforms.get('ground')!, startX: -1000000 });
    controller.handleActionResult({ ok: true, requestId: send.mock.lastCall![0].requestId, platformId: 'ground', message: '-1000000' });
    expect(send.mock.lastCall![0]).toMatchObject({ field: 'startX', operation: 'previous' });
    controller.handleActionResult({ ok: false, requestId: send.mock.lastCall![0].requestId, message: 'End of range.' });
    expect(cancel).toHaveBeenCalled();
    expect(send.mock.lastCall![0]).toMatchObject({ field: 'startY', operation: 'previous' });
  });

  it('calculates a queued property adjustment from the normalized server bounds', () => {
    const { controller, state, send, updateStatus } = setup();
    controller.openList();
    controller.handleList('ArrowDown', 'ArrowDown');
    controller.handleList('Enter', 'Enter');
    controller.handleActions('ArrowDown', 'ArrowDown');
    controller.handleActions('Enter', 'Enter');
    state.ui.nicknameInput = '100';
    controller.handleEdit('Enter', 'Enter');
    controller.handleActions('ArrowDown', 'ArrowDown');
    controller.handleActions('ArrowDown', 'ArrowDown');
    controller.handleActions('ArrowRight', 'ArrowRight');
    updateStatus.mockClear();

    state.world.upsert('platforms', { ...state.world.platforms.get('ground')!, startX: 40, endX: 100 });
    controller.handleActionResult({ ok: true, requestId: send.mock.lastCall![0].requestId, platformId: 'ground', message: '40 to 100' });
    expect(send.mock.lastCall![0]).toMatchObject({ field: 'endX', operation: 'next' });
    expect(updateStatus).not.toHaveBeenCalled();
    state.world.upsert('platforms', { ...state.world.platforms.get('ground')!, endX: 101 });
    controller.handleActionResult({ ok: true, requestId: send.mock.lastCall![0].requestId, platformId: 'ground', message: '101' });
    expect(updateStatus).toHaveBeenLastCalledWith('101');
  });
  it('keeps the displayed revision while a typed edit is open', () => {
    const { controller, state, send } = setup();
    controller.openList();
    controller.handleList('ArrowDown', 'ArrowDown');
    controller.handleList('Enter', 'Enter');
    controller.handleActions('Enter', 'Enter');
    const revision = state.world.platforms.get('ground')!.editor!.revision;
    state.world.upsert('platforms', { ...state.world.platforms.get('ground')!, name: 'Another builder' });
    state.ui.nicknameInput = 'My draft';
    controller.handleEdit('Enter', 'Enter');
    expect(send.mock.lastCall![0]).toMatchObject({ field: 'name', value: 'My draft', expectedRevision: revision });
    expect(state.world.platforms.get('ground')!.name).toBe('Another builder');
  });

});

it('keeps the selected platform identity after an in-place sort change before Enter', () => {
  const test = setup(); test.controller.openList();
  test.controller.handleList('ArrowDown', 'ArrowDown');
  const ground = test.state.world.platforms.get('ground')!;
  test.state.world.upsert('platforms', { ...ground, sortKey: 'z' });
  test.state.world.upsert('platforms', { ...ground, id: 'other', name: 'Other', sortKey: 'a' });
  test.controller.reconcileWorld();
  test.controller.handleList('Enter', 'Enter');
  test.controller.handleActions('Enter', 'Enter');
  expect(test.state.ui.nicknameInput).toBe('Ground');
});

it('reconciles a removed selected property before interpreting adjustment input', () => {
  const test = setup(); test.controller.openList();
  test.controller.handleList('ArrowDown', 'ArrowDown'); test.controller.handleList('Enter', 'Enter');
  const fields = test.state.world.platforms.get('ground')!.editor!.fields;
  fields.splice(fields.findIndex(row => row.id === 'name'), 1);
  test.controller.handleActions('ArrowRight', 'ArrowRight');
  expect(test.send.mock.lastCall![0]).toMatchObject({ field: 'startX', operation: 'next' });
});

it('keeps a stale platform draft for informed retry against the current revision', () => {
  const t = setup(); t.controller.openList(); t.controller.handleList('ArrowDown', 'ArrowDown'); t.controller.handleList('Enter', 'Enter');
  t.controller.handleActions('Enter', 'Enter'); t.state.ui.nicknameInput = 'My draft'; t.controller.handleEdit('Enter', 'Enter');
  const requestId = t.send.mock.lastCall![0].requestId;
  t.state.world.upsert('platforms', { ...t.state.world.platforms.get('ground')!, name: 'Current server name' });
  t.controller.handleActionResult({ ok: false, requestId, message: 'Changed.' });
  expect(t.state.ui.mode).toBe('worldBuilderPlatformEdit'); expect(t.state.ui.nicknameInput).toBe('My draft');
  expect(t.updateStatus).toHaveBeenLastCalledWith('Changed. Current value: Current server name. Your draft: My draft.');
  t.controller.handleEdit('Enter', 'Enter');
  expect(t.send.mock.lastCall![0]).toMatchObject({ field: 'name', value: 'My draft', expectedRevision: t.state.world.platforms.get('ground')!.editor!.revision });
});

it('returns to the same platform property and retires edits whose projected field disappears', () => {
  const t = setup(); t.controller.openList(); t.controller.handleList('ArrowDown', 'ArrowDown'); t.controller.handleList('Enter', 'Enter');
  t.controller.handleActions('ArrowDown', 'ArrowDown'); t.controller.handleActions('Enter', 'Enter');
  t.controller.handleEdit('Escape', 'Escape'); expect(t.updateStatus).toHaveBeenLastCalledWith('Start X: 0');
  t.controller.handleActions('Enter', 'Enter');
  const fields = t.state.world.platforms.get('ground')!.editor!.fields;
  fields.splice(fields.findIndex(row => row.id === 'startX'), 1);
  t.controller.handleEdit('Enter', 'Enter');
  expect(t.send).not.toHaveBeenCalled(); expect(t.state.ui.mode).toBe('worldBuilderPlatformActions');
  expect(t.updateStatus).toHaveBeenLastCalledWith('This property is no longer editable.');
});

it('retires a platform delegated choice on reset and does not accept its late callback', () => {
  const t = setup(); t.controller.openList(); t.controller.handleList('ArrowDown', 'ArrowDown'); t.controller.handleList('Enter', 'Enter');
  for (let i = 0; i < 6; i++) t.controller.handleActions('ArrowDown', 'ArrowDown');
  t.controller.handleActions('Enter', 'Enter');
  const request = t.openOptionSelector.mock.lastCall![0];
  t.controller.reset(); request.onSelect('wood');
  expect(t.closeOptionSelector).toHaveBeenCalledExactlyOnceWith(request); expect(t.send).not.toHaveBeenCalled();
});

it('rechecks changed platform field limits and permission through the open editor', () => {
  const t = setup(); t.controller.openList(); t.controller.handleList('ArrowDown', 'ArrowDown'); t.controller.handleList('Enter', 'Enter');
  t.controller.handleActions('Enter', 'Enter'); t.state.ui.nicknameInput = 'Long draft';
  t.state.world.platforms.get('ground')!.editor!.fields.find(row => row.id === 'name')!.maxLength = 3;
  t.controller.handleEdit('Enter', 'Enter');
  expect(t.updateStatus).toHaveBeenLastCalledWith('Name must contain 1 to 3 characters.'); expect(t.send).not.toHaveBeenCalled();
  t.state.session.builderCatalog.root = []; t.controller.handleEdit('Enter', 'Enter');
  expect(t.state.ui.mode).toBe('normal'); expect(t.send).not.toHaveBeenCalled();
});

it('opens platform environmental effects through the projected effects valueType', () => {
  const test = setup();
  test.controller.openList();
  test.controller.handleList('ArrowDown', 'ArrowDown');
  test.controller.handleList('Enter', 'Enter');
  const fields = test.state.world.platforms.get('ground')!.editor!.fields;
  for (let i = 0; i < fields.findIndex(field => field.valueType === 'effects'); i++) test.controller.handleActions('ArrowDown', 'ArrowDown');
  test.controller.handleActions('Space', ' ');
  expect(test.updateStatus.mock.lastCall![0]).toContain('An empty chain leaves this space unconfigured.');
  test.controller.handleActions('Enter', 'Enter');
  expect(test.openEnvironmentEffects).toHaveBeenCalledWith('platform', 'ground', expect.any(Function));
  expect(test.send).not.toHaveBeenCalled();
  expect(test.state.ui.mode).toBe('effectSelect');
  const [, , returnFromEffects] = test.openEnvironmentEffects.mock.lastCall!;
  test.openEnvironmentEffects.mock.results.at(-1)!.value();
  returnFromEffects();
  expect(test.state.ui.mode).toBe('worldBuilderPlatformActions');
  test.controller.handleActions('Space', ' ');
  expect(test.updateStatus.mock.lastCall![0]).toContain('An empty chain leaves this space unconfigured.');
});

it('retires platform effects when their platform disappears and ignores the old callback', () => {
  const t = setup();
  t.controller.openList(); t.controller.handleList('ArrowDown', 'ArrowDown'); t.controller.handleList('Enter', 'Enter');
  const fields = t.state.world.platforms.get('ground')!.editor!.fields;
  for (let i = 0; i < fields.findIndex(field => field.valueType === 'effects'); i++) t.controller.handleActions('ArrowDown', 'ArrowDown');
  t.controller.handleActions('Enter', 'Enter');
  const [, , lateReturn] = t.openEnvironmentEffects.mock.lastCall!;
  t.state.world.remove('platforms', 'ground');
  t.controller.reconcileWorld();
  expect(t.stopEnvironmentEffects).toHaveBeenCalledOnce();
  expect(t.state.ui.mode).toBe('worldBuilderPlatformList');
  lateReturn();
  expect(t.state.ui.mode).toBe('worldBuilderPlatformList');
  expect(t.send).not.toHaveBeenCalled();
});

it('adjusts environment priority through shared controls and announces only the accepted value', () => {
  const test = setup();
  test.controller.openList();
  test.controller.handleList('ArrowDown', 'ArrowDown');
  test.controller.handleList('Enter', 'Enter');
  const fields = test.state.world.platforms.get('ground')!.editor!.fields;
  for (let i = 0; i < fields.findIndex(field => field.id === 'environmentPriority'); i++) test.controller.handleActions('ArrowDown', 'ArrowDown');
  test.updateStatus.mockClear();
  test.controller.handleActions('ArrowRight', 'ArrowRight');
  expect(test.send.mock.lastCall![0]).toMatchObject({ type: 'platform_update', field: 'environmentPriority', operation: 'next', expectedRevision: expect.any(String) });
  expect(test.updateStatus).not.toHaveBeenCalled();
  test.state.world.upsert('platforms', { ...test.state.world.platforms.get('ground')!, environmentPriority: 1 });
  test.controller.handleActionResult({ ok: true, requestId: test.send.mock.lastCall![0].requestId, message: '1', platformId: 'ground' });
  expect(test.updateStatus.mock.calls).toEqual([['1']]);
});
