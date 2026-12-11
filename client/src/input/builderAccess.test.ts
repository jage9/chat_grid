import { describe, expect, it, vi } from 'vitest';
import access from './builderAccess.fixture';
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
  const runContextAction = vi.fn();
  const announceMenuEntry = vi.fn();
  const controller = createWorldBuilderController({
    state,
    send,
    runContextAction,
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
  return { state, controller, runContextAction, announceMenuEntry };
}

describe('projected builder access', () => {
  it('opens the current issues report and restores focus on Escape', () => {
    const { controller, state, runContextAction, announceMenuEntry } = setup();
    controller.open();
    controller.handleRoot('ArrowDown', 'ArrowDown');
    controller.handleRoot('Enter', 'Enter');
    expect(runContextAction.mock.lastCall?.slice(0, 2)).toEqual(['worldIssues', access.platformOnly[1].executor]);
    const report = { ok: true, readout: { title: 'World issues', lines: ['West ramp, end at 1, 2, 38 needs a platform.'] } };
    runContextAction.mock.lastCall![2](report);
    expect(announceMenuEntry).toHaveBeenLastCalledWith('World issues', report.readout.lines[0]);
    controller.handleIssues('Escape', 'Escape');
    expect(announceMenuEntry).toHaveBeenLastCalledWith('World Builder', 'World issues');
    controller.handleRoot('Enter', 'Enter');
    state.session.builderCatalog.root = access.revoked;
    controller.reconcileAccess();
    runContextAction.mock.lastCall![2](report);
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
