import { readFileSync } from 'node:fs';
import { describe, expect, it, vi } from 'vitest';
import { createInitialState, type AmbianceRegion } from '../state/gameState';
import type { BuilderAuthoring, IncomingMessage, OutgoingMessage } from '../network/protocol';
import { createWorldBuilderController } from './worldBuilderController';
import type { ProjectedBuilderField } from './builderFieldSession';
import access from './builderAccess.fixture.json';
import presentation from './builderPresentation.fixture.json';

function setup(openSoundPicker?: Parameters<typeof createWorldBuilderController>[0]['openSoundPicker']) {
  const state = createInitialState();
  state.session.builderCatalog.root = access.structure;
  state.session.serverCapabilities = ['builder_action_ids', 'builder_authoring', ...(openSoundPicker ? ['sound_library'] : [])];
  state.session.builderCatalog.ambiance = JSON.parse(readFileSync(new URL('../../../server/app/builder_fields/ambiance.json', import.meta.url), 'utf8'));
  state.session.builderCatalog.ambiance.find((row) => row.id === 'type')!.options = [{ id: 'rain', label: 'Rain' }, { id: 'wind', label: 'Wind' }];
  const area: AmbianceRegion = { id: 'area', name: 'Courtyard', soundId: 'rain', startZ: 40, endZ: 40,
    startX: 4, startY: 4, endX: 8, endY: 7, volume: 25, fadeDistance: 3,
    listEntry: presentation.find((entry) => entry.kind === 'ambiance')!.listEntry };
  state.world.upsert('ambiances', area);
  const send = vi.fn<(packet: OutgoingMessage) => void>();
  const status = vi.fn(); const announce = vi.fn(); const choose = vi.fn(); const confirm = vi.fn();
  const controller = createWorldBuilderController({ state, send,
    updateStatus: status, announceMenuEntry: announce, blip: vi.fn(), confirm: vi.fn(), cancel: vi.fn(),
    applyTextInputEdit: vi.fn(), setReplaceTextOnNextType: vi.fn(), openOptionSelector: choose, openConfirmation: confirm, openSoundPicker });
  controller.setAmbianceTypes([{ id: 'rain', title: 'Rain', url: '' }, { id: 'wind', title: 'Wind', url: '' }]);
  let revision = 0;
  function reply(ok = true, message = '', overrides: Partial<Extract<IncomingMessage, { type: 'builder_authoring_result' }>> = {}) {
    state.world.upsert('ambiances', area);
    const packet = send.mock.lastCall![0] as BuilderAuthoring;
    const current = state.world.ambiances.get('area')!;
    const values = { ...current, type: current.soundId, slideX: current.startX, slideY: current.startY, slideZ: current.startZ } as unknown as Record<string, string | number>;
    const fields: ProjectedBuilderField[] = state.session.builderCatalog.ambiance
      .filter((row) => row.context !== 'list' && row.context !== 'draft')
      .map((row) => ({ ...row, value: values[row.id],
        ...(row.id === 'slideX' ? { displayValue: '4 to 8', range: { min: -100, max: 96, step: 1 } } : {}),
        ...(row.id === 'slideZ' ? { displayValue: `${current.startZ} to ${current.endZ}` } : {}),
        ...(row.id === 'startX' ? { range: { min: -100, max: 8, step: 1 } } : {}) }));
    controller.handleAuthoringResult({ type: 'builder_authoring_result', requestId: packet.requestId,
      kind: 'ambiance', action: packet.action, ok, message, targetId: 'area', revision: String(++revision),
      entity: { ...current }, fields, ...overrides });
  }
  function openArea() {
    controller.open(); controller.handleRoot('ArrowDown', 'ArrowDown'); controller.handleRoot('Enter', 'Enter');
    controller.handleAmbianceList('ArrowDown', 'ArrowDown'); controller.handleAmbianceList('Enter', 'Enter');
    expect(send.mock.lastCall![0]).toMatchObject({ type: 'builder_authoring', action: 'inspect', targetId: 'area' });
    reply(); send.mockClear();
  }
  openArea();
  function focus(field: string) {
    const index = state.session.builderCatalog.ambiance.filter(row => row.context !== 'list' && row.context !== 'draft').findIndex(row => row.id === field);
    expect(index).toBeGreaterThanOrEqual(0);
    for (let i = 0; i < index; i++) controller.handleAmbianceActions('ArrowDown', 'ArrowDown');
  }
  return { controller, state, area, send, status, announce, choose, confirm, reply, openArea, focus };
}

describe('ambiance field projections', () => {
  it('lists every elevation, retains selection and puts Add ambiance first', () => {
    const test = setup();
    test.controller.handleAmbianceActions('Escape', 'Escape');
    expect(test.announce).toHaveBeenLastCalledWith('Ambiances', expect.stringContaining('elevation 40'));
    test.controller.handleAmbianceList('ArrowUp', 'ArrowUp');
    expect(test.status).toHaveBeenLastCalledWith('Add ambiance');
    test.controller.handleAmbianceList('Enter', 'Enter');
    expect(test.send.mock.lastCall![0]).toMatchObject({ type: 'ambiance_add' });
  });

  it('uses the projected geometry display, dynamic bounds and help', () => {
    const test = setup();
    test.focus('slideX');
    expect(test.status).toHaveBeenLastCalledWith('Slide X: 4 to 8');
    test.controller.handleAmbianceActions('Space', ' ');
    expect(test.status).toHaveBeenLastCalledWith(expect.stringContaining('Range: -100 to 96 step 1.'));
    test.controller.handleAmbianceActions('ArrowRight', 'ArrowRight');
    expect(test.send.mock.lastCall![0]).toMatchObject({ type: 'builder_authoring', kind: 'ambiance', action: 'set',
      targetId: 'area', field: 'slideX', operation: 'next', expectedRevision: '1' });
    expect(test.area.startX).toBe(4);
  });

  it('queues volume arrows and announces only accepted values', () => {
    const test = setup();
    test.focus('volume');
    test.status.mockClear();
    test.controller.handleAmbianceActions('ArrowRight', 'ArrowRight');
    test.controller.handleAmbianceActions('ArrowRight', 'ArrowRight');
    expect(test.send).toHaveBeenCalledTimes(1);
    expect(test.status).not.toHaveBeenCalled();
    test.area.volume = 30;
    test.reply();
    expect(test.status.mock.calls).toEqual([['30']]);
    expect(test.send.mock.lastCall![0]).toMatchObject({ field: 'volume', operation: 'next', expectedRevision: '2' });
    test.reply(false, 'Object changed.');
    expect(test.status).toHaveBeenLastCalledWith('Object changed.');
  });

  it('keeps name text and sound choices in the shared controls', () => {
    const test = setup();
    test.controller.handleAmbianceActions('Enter', 'Enter');
    expect(test.choose.mock.lastCall![0].options).toEqual([{ id: 'rain', label: 'Rain' }, { id: 'wind', label: 'Wind' }]);
    test.choose.mock.lastCall![0].onCancel();
    test.controller.handleAmbianceActions('ArrowDown', 'ArrowDown');
    test.controller.handleAmbianceActions('Enter', 'Enter');
    test.state.ui.nicknameInput = 'Garden';
    test.controller.handleAmbianceEdit('Enter', 'Enter');
    expect(test.send.mock.lastCall![0]).toMatchObject({ type: 'builder_authoring', action: 'set', field: 'name', value: 'Garden' });
    expect(test.area.name).toBe('Courtyard');
  });

  it('edits the lower Z boundary through the ambiance property menu', () => {
    const test = setup();
    test.focus('startZ');
    expect(test.status).toHaveBeenLastCalledWith('Start Z: 40');
    test.controller.handleAmbianceActions('Space', ' ');
    expect(test.status).toHaveBeenLastCalledWith(expect.stringContaining('Move the lower boundary while keeping the upper boundary fixed.'));
    test.controller.handleAmbianceActions('Enter', 'Enter');
    expect(test.state.ui.mode).toBe('worldBuilderAmbianceEdit');
    expect(test.state.ui.nicknameInput).toBe('40');
    test.state.ui.nicknameInput = '-25';
    test.status.mockClear();
    test.controller.handleAmbianceEdit('Enter', 'Enter');
    expect(test.send.mock.lastCall![0]).toMatchObject({ type: 'builder_authoring', kind: 'ambiance', action: 'set',
      field: 'startZ', value: -25, expectedRevision: '1' });
    expect(test.state.ui.mode).toBe('worldBuilderAmbianceActions');
    test.area.startZ = -25;
    test.reply();
    expect(test.status.mock.calls).toEqual([['-25']]);
    test.controller.handleAmbianceActions('ArrowRight', 'ArrowRight');
    expect(test.send.mock.lastCall![0]).toMatchObject({ field: 'startZ', operation: 'next', expectedRevision: '2' });
    test.area.startZ = -20;
    test.reply(false, 'Ambiance changed. Review and retry.');
    expect(test.status).toHaveBeenLastCalledWith('Ambiance changed. Review and retry.');
    test.controller.handleAmbianceActions('Enter', 'Enter');
    expect(test.state.ui.nicknameInput).toBe('-20');
  });

  it('slides the whole Z span through the shared server-confirmed range control', () => {
    const test = setup();
    test.focus('slideZ');
    expect(test.status).toHaveBeenLastCalledWith('Slide Z: 40 to 40');
    test.status.mockClear();
    test.controller.handleAmbianceActions('ArrowRight', 'ArrowRight');
    expect(test.send.mock.lastCall![0]).toMatchObject({ field: 'slideZ', operation: 'next' });
    expect(test.status).not.toHaveBeenCalled();
    test.area.startZ = 41;
    test.area.endZ = 41;
    test.reply();
    expect(test.status.mock.calls).toEqual([['41 to 41']]);
  });

  it('assigns the resource selected from the library against the inspected ambiance revision', () => {
    const openSoundPicker = vi.fn<NonNullable<Parameters<typeof createWorldBuilderController>[0]['openSoundPicker']>>(() => true);
    const test = setup(openSoundPicker);
    test.controller.handleAmbianceActions('Enter', 'Enter');
    const picker = openSoundPicker.mock.lastCall![0];
    expect(picker).toMatchObject({ purpose: 'ambiance', current: 'rain' });
    expect(test.choose).not.toHaveBeenCalled();
    picker.onSelect?.('sound:airport');
    expect(test.send.mock.lastCall![0]).toMatchObject({
      type: 'builder_authoring', kind: 'ambiance', action: 'set', field: 'type', value: 'sound:airport', expectedRevision: '1',
    });
  });

  it('handles deleted selections and confirms deletion through the existing flow', () => {
    const test = setup();
    test.controller.handleAmbianceActions('KeyD', 'd');
    test.controller.handleAmbianceActions('Enter', 'Enter');
    test.confirm.mock.lastCall![0].onConfirm();
    expect(test.send.mock.lastCall![0]).toMatchObject({ type: 'ambiance_delete', ambianceId: 'area' });
    test.openArea();
    test.state.world.remove('ambiances', 'area');
    test.controller.handleAmbianceActions('Enter', 'Enter');
    expect(test.state.ui.mode).toBe('worldBuilderAmbianceList');
    expect(test.status).toHaveBeenLastCalledWith('Ambiance no longer exists.');
  });
});
