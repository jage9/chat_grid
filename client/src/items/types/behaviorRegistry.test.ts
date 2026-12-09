import { describe, expect, it } from 'vitest';
import { orderedBehaviorPlugins } from './behaviorRegistry';
import type { ItemBehaviorPlugin } from './runtimeShared';
import { itemBehaviorPlugin as panel } from './examples/displayPanel';
import { incomingMessageSchema } from '../../network/protocol';
import panelFlow from '../../network/fixtures/itemSessionPanel.json';
import { closeItemSessionUi } from '../../input/itemSessionLifecycle';
import type { GameMode } from '../../state/interfaceState';

const plugin = (id: string, order: number): ItemBehaviorPlugin => ({ id, order, create: () => ({}) });

describe('item behavior package registration', () => {
  it('orders independently of discovery order without mutating registrations', () => {
    const plugins = [plugin('b', 2), plugin('z', 1), plugin('a', 1)];
    expect(orderedBehaviorPlugins(plugins).map((entry) => entry.id)).toEqual(['a', 'z', 'b']);
    expect(plugins[0].id).toBe('b');
  });
  it('rejects duplicate identities and mode ownership', () => {
    expect(() => orderedBehaviorPlugins([plugin('a', 1), plugin('a', 2)])).toThrow('duplicate');
    expect(() => orderedBehaviorPlugins([
      { ...plugin('a', 1), modes: ['pianoUse'] }, { ...plugin('b', 2), modes: ['pianoUse'] },
    ])).toThrow('Duplicate item mode owner');
  });
  it('rejects invalid or conflicting session kinds and foreign mode namespaces before construction', () => {
    for (const kind of ['', ' ', 'x'.repeat(97), 'interaction']) {
      expect(() => orderedBehaviorPlugins([{ ...panel, sessionKinds: [kind] }])).toThrow('session kind');
    }
    expect(() => orderedBehaviorPlugins([panel, { ...plugin('other', 1), sessionKinds: panel.sessionKinds }])).toThrow('session kind');
    expect(() => orderedBehaviorPlugins([{ ...panel, modes: ['item:other/panel'] }])).toThrow('namespace');
  });
});
import { vi } from 'vitest';
import { ItemBehaviorRegistry } from './behaviorRegistry';
import type { ItemBehaviorDeps } from './runtimeShared';

vi.mock('./interactionBehavior', () => ({ createInteractionBehavior: () => ({}) }));

it('routes the installed panel’s server packets, Escape and matching overlay closure to its owner', async () => {
  const opened = incomingMessageSchema.parse(panelFlow[0]);
  const closed = incomingMessageSchema.parse(panelFlow[1]);
  if (opened.type !== 'item_interaction_result' || closed.type !== 'item_session_closed') throw new Error('Invalid panel fixture');
  const other = vi.fn(() => true);
  const state = { ui: { mode: 'normal' as GameMode }, world: { items: new Map([['panel', { type: 'display_panel' }]]) } };
  const send = vi.fn();
  const status = vi.fn();
  const registry = new ItemBehaviorRegistry({ state, signalingSend: send, updateStatus: status } as unknown as ItemBehaviorDeps, [
    { ...plugin('other', 1), create: () => ({ onIncomingMessage: other, handleModeInput: other }) },
    panel,
  ]);
  await expect(registry.onIncomingMessage({ ...opened, sessionKind: 'uninstalled' })).resolves.toBe(false);
  await expect(registry.onIncomingMessage({ ...opened, itemId: 'other' })).resolves.toBe(false);
  await expect(registry.onIncomingMessage(opened)).resolves.toBe(true);
  expect(state.ui.mode).toBe('item:display_panel/readout');
  expect(status).toHaveBeenLastCalledWith('Panel location: 3, 4, 0.');
  expect(registry.handleModeInput(state.ui.mode, { code: 'Escape', key: 'Escape', ctrlKey: false, shiftKey: false })).toBe(true);
  expect(send).toHaveBeenCalledWith({ type: 'item_session_exit', itemId: 'panel', sessionId: 'panel-session' });
  expect(state.ui.mode).toBe('normal');
  await expect(registry.onIncomingMessage(opened)).resolves.toBe(true);
  const modes = registry.sessionModes(closed.kind);
  const routes = { mode: 'commandPalette' as const, commandPaletteReturnMode: state.ui.mode, helpViewerReturnMode: state.ui.mode };
  state.ui.mode = 'commandPalette';
  for (const stale of [{ ...closed, itemId: 'other' }, { ...closed, sessionId: 'old' }, { ...closed, kind: 'uninstalled' }]) {
    expect(closeItemSessionUi(routes, modes, await registry.onIncomingMessage(stale))).toEqual(routes);
  }
  expect(closeItemSessionUi(routes, modes, await registry.onIncomingMessage(closed))).toEqual({
    mode: 'normal', commandPaletteReturnMode: 'normal', helpViewerReturnMode: 'normal',
  });
  expect(status).toHaveBeenLastCalledWith(closed.reason);
  expect(other).not.toHaveBeenCalled();
});

it('rejects exclusive packet and command ownership conflicts', () => {
  expect(() => orderedBehaviorPlugins([
    { ...plugin('a', 1), packets: ['item_piano_note'] }, { ...plugin('b', 2), packets: ['item_piano_note'] },
  ])).toThrow('Duplicate item packet owner');
  expect(() => orderedBehaviorPlugins([
    { ...plugin('a', 1), commands: ['custom'] }, { ...plugin('b', 2), commands: ['custom'] },
  ])).toThrow('Duplicate item command owner');
});

it('loads declarations without resources and rejects a runtime claim without a runtime', () => {
  const formatPropertyEcho = vi.fn(() => 'Package detail');
  const registry = new ItemBehaviorRegistry({} as ItemBehaviorDeps, [{ id: 'shape', order: 1, formatPropertyEcho }]);
  const item = { type: 'shape' } as import('../../state/gameState').WorldItem;
  expect(registry.formatPropertyEcho(item, item, 'height', '4')).toBe('Package detail');
  const ordinary = { ...item, type: 'ordinary' };
  expect(registry.formatPropertyEcho(ordinary, ordinary, 'height', '4')).toBe('4');
  expect(() => new ItemBehaviorRegistry({} as ItemBehaviorDeps, [{ id: 'broken', order: 1, modes: ['pianoUse'] }]))
    .toThrow('Missing item runtime: broken');
  expect(() => new ItemBehaviorRegistry({} as ItemBehaviorDeps, [{ id: 'panel', order: 1, sessionKinds: ['panel'] }]))
    .toThrow('Missing item runtime: panel');
});

it('rolls back all constructed resources when initialization fails, despite cleanup failure', async () => {
  const report = vi.spyOn(console, 'error').mockImplementation(() => {});
  const released: string[] = [];
  const registry = new ItemBehaviorRegistry({} as ItemBehaviorDeps, [
    { ...plugin('a', 1), create: () => ({ onCleanup: () => { released.push('a'); } }) },
    { ...plugin('b', 2), create: () => ({ onInit: () => { throw new Error('init'); }, onCleanup: () => { released.push('b'); throw new Error('cleanup'); } }) },
    { ...plugin('c', 3), create: () => ({ onCleanup: () => { released.push('c'); } }) },
  ]);
  await expect(registry.initialize()).rejects.toThrow('Item initialization failed');
  expect(released).toEqual(['c', 'b', 'a']);
  registry.cleanup();
  expect(released).toHaveLength(3);
  expect(report).toHaveBeenCalledOnce();
  report.mockRestore();
});

it('routes exclusively owned packets only to their registered handler', async () => {
  const owner = vi.fn(() => true); const unrelated = vi.fn(() => true);
  const registry = new ItemBehaviorRegistry({} as ItemBehaviorDeps, [
    { ...plugin('a', 1), create: () => ({ onIncomingMessage: unrelated }) },
    { ...plugin('b', 2), packets: ['pong'], create: () => ({ onIncomingMessage: owner }) },
  ]);
  const message = { type: 'pong' as const, clientSentAt: 1 };
  await expect(registry.onIncomingMessage(message)).resolves.toBe(true);
  expect(owner).toHaveBeenCalledWith(message);
  expect(unrelated).not.toHaveBeenCalled();
});


it('continues teardown after a failure and routes declared commands to their owner', () => {
  const report = vi.spyOn(console, 'error').mockImplementation(() => {});
  const released: string[] = [];
  const unrelated = vi.fn(() => true); const owner = vi.fn(() => true);
  const registry = new ItemBehaviorRegistry({} as ItemBehaviorDeps, [
    { ...plugin('a', 1), create: () => ({ runModeCommand: unrelated, onCleanup: () => { released.push('a'); } }) },
    { ...plugin('b', 2), commands: ['special'], create: () => ({ runModeCommand: owner, onCleanup: () => { released.push('b'); throw new Error('failure'); } }) },
  ]);
  expect(registry.runModeCommand('normal', 'special')).toBe(true);
  expect(owner).toHaveBeenCalledWith('normal', 'special');
  expect(unrelated).not.toHaveBeenCalled();
  expect(() => registry.cleanup()).not.toThrow();
  expect(released).toEqual(['b', 'a']);
  expect(report).toHaveBeenCalledOnce();
  report.mockRestore();
});

it('releases earlier packages when later construction fails', () => {
  const cleanup = vi.fn();
  expect(() => new ItemBehaviorRegistry({} as ItemBehaviorDeps, [
    { ...plugin('a', 1), create: () => ({ onCleanup: cleanup }) },
    { ...plugin('b', 2), create: () => { throw new Error('factory'); } },
  ])).toThrow('factory');
  expect(cleanup).toHaveBeenCalledOnce();
});

it('requires a registered runtime for types that reserve their own playback', () => {
  expect(() => new ItemBehaviorRegistry({} as ItemBehaviorDeps, [
    { ...plugin('custom', 1), ownsItemPlayback: true },
  ])).toThrow('Missing item playback runtime: custom');
});

it('keeps an unrelated item packet from refreshing an open package palette', () => {
  const registry = new ItemBehaviorRegistry({} as ItemBehaviorDeps, [
    { ...plugin('piano', 1), packets: ['item_piano_status'],
      create: () => ({ onIncomingMessage: () => true, canOpenModeCommandPalette: mode => mode === 'pianoUse' }) },
    { ...plugin('radio', 2), packets: ['item_use_sound'], create: () => ({ onIncomingMessage: () => true }) },
  ]);
  expect(registry.shouldRefreshModeCommands('pianoUse', { type: 'item_use_sound', itemId: 'radio', sound: '/a.ogg', x: 0, y: 0, z: 0, acousticZoneId: 'floor:0' })).toBe(false);
  expect(registry.shouldRefreshModeCommands('pianoUse', { type: 'item_piano_status', itemId: 'instrument', event: 'controls' })).toBe(true);
});
