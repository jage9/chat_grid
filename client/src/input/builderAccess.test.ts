import { describe, expect, it, vi } from 'vitest';
import access from './builderAccess.fixture.json';
import { createInitialState } from '../state/gameState';
import { createWorldBuilderController } from './worldBuilderController';

function setup() {
  const state = createInitialState();
  state.session.builderCatalog.root = access.platformOnly;
  state.session.builderCatalog.platform = [
    { id: 'add', label: 'Add platform', tooltip: '', context: 'list' },
    { id: 'name', label: 'Name', tooltip: '', valueType: 'text', maxLength: 40 },
  ];
  state.ui.mode = 'normal';
  const send = vi.fn();
  const announceMenuEntry = vi.fn();
  const controller = createWorldBuilderController({
    state,
    send,
    updateStatus: vi.fn(),
    announceMenuEntry,
    blip: vi.fn(),
    confirm: vi.fn(),
    cancel: vi.fn(),
    applyTextInputEdit: vi.fn(),
    setReplaceTextOnNextType: vi.fn(),
    openOptionSelector: vi.fn(),
    openConfirmation: vi.fn(),
  });
  return { state, controller, send, announceMenuEntry };
}

describe('projected builder access', () => {
  it('opens the current issues report and restores focus on Escape', () => {
    const { controller, state, send, announceMenuEntry } = setup();
    controller.open();
    controller.handleRoot('ArrowDown', 'ArrowDown');
    controller.handleRoot('Enter', 'Enter');
    const request = send.mock.lastCall![0];
    expect(request).toMatchObject({ type: 'world_readout', kind: 'worldIssues' });
    const report = { ...request, type: 'world_readout_result', issues: ['West ramp, end at 1, 2, 38 needs a platform.'], entries: [], text: '', hasStructures: false };
    controller.handleReadoutResult(report);
    expect(announceMenuEntry).toHaveBeenLastCalledWith('World issues', report.issues[0]);
    controller.handleIssues('Escape', 'Escape');
    expect(announceMenuEntry).toHaveBeenLastCalledWith('World Builder', 'World issues');
    controller.handleRoot('Enter', 'Enter');
    state.session.builderCatalog.root = access.revoked;
    controller.reconcileAccess();
    controller.handleReadoutResult({ ...report, requestId: send.mock.lastCall![0].requestId });
    expect(state.ui.mode).toBe('normal');
    expect(announceMenuEntry).toHaveBeenLastCalledWith('World Builder', 'World issues');
  });
  it('routes from the projected root independently of raw permissions', () => {
    const { state, controller } = setup();
    controller.open();
    expect(controller.hasActions()).toBe(true);
    controller.handleRoot('Enter', 'Enter');
    expect(state.ui.mode).toBe('worldBuilderPlatformList');
  });

  it('closes an open screen when the projected category is revoked', () => {
    const { state, controller } = setup();
    controller.open();
    controller.handleRoot('Enter', 'Enter');
    state.session.builderCatalog.root = access.revoked;
    controller.reconcileAccess();
    expect(state.ui.mode).toBe('normal');
  });

  it('keeps the root screen open when its projected category remains available', () => {
    const { state, controller } = setup();
    controller.open();
    state.session.builderCatalog.root = access.platformOnly;
    controller.reconcileAccess();
    expect(state.ui.mode).toBe('worldBuilder');
  });
});
