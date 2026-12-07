import { describe, expect, it, vi } from 'vitest';
import { incomingMessageSchema, type IncomingMessage } from '../network/protocol';
import { SessionState } from './sessionState';

function welcome(preflight = false): Extract<IncomingMessage, { type: 'welcome' }> {
  return incomingMessageSchema.parse({ type: 'welcome', preflight, id: 'self', users: [],
    player: { id: 'self', nickname: 'Self', x: 1, y: 2, z: 0, facingDeg: 0, acousticZoneId: 'floor:0' },
    uiDefinitions: { itemTypeOrder: [], itemTypes: [], commandAccess: { addItem: true }, builderCatalog: { root: [{ id: 'wall', label: 'Walls', tooltip: '' }] } },
    serverInfo: { instanceId: 'grid', capabilities: ['builder_authoring'] },
  }) as Extract<IncomingMessage, { type: 'welcome' }>;
}

describe('session-owned effective projections', () => {
  it('ignores version preflight and publishes accepted welcome grants together', () => {
    const state = new SessionState(); const observe = vi.fn(); state.subscribe(observe);
    state.applyWelcome(welcome(true));
    expect(state.running).toBe(false); expect(observe).not.toHaveBeenCalled();
    state.applyWelcome(welcome());
    expect(observe).toHaveBeenCalledOnce();
    expect(state.running).toBe(true); expect(state.commandAccess?.addItem).toBe(true);
    expect(state.serverCapabilities).toEqual(['builder_authoring']);
    expect(state.builderCatalog.root?.[0].id).toBe('wall');
  });

  it('publishes a role refresh atomically without changing previous projections', () => {
    const state = new SessionState(); state.applyWelcome(welcome());
    const previous = state.snapshot;
    const observe = vi.fn(() => {
      expect(state.commandAccess?.addItem).toBe('Not allowed.');
      expect(state.builderCatalog.root).toEqual([]);
      expect(state.userActions).toEqual([]);
      expect(state.running).toBe(true);
    });
    const stop = state.subscribe(observe);
    state.applyPermissions({ type: 'auth_permissions', role: 'visitor', voiceSendAllowed: false,
      commandAccess: { addItem: 'Not allowed.' }, builderMenu: [], userActions: [] });
    expect(observe).toHaveBeenCalledOnce();
    expect(previous.commandAccess?.addItem).toBe(true);
    expect(previous.builderCatalog.root?.[0].id).toBe('wall');
    stop(); state.reset(); expect(observe).toHaveBeenCalledOnce();
  });

  it('removes old grants, catalogs, door offers and text policy on disconnect', () => {
    const state = new SessionState(); state.applyWelcome(welcome());
    state.reset();
    expect(state.running).toBe(false); expect(state.commandAccess).toBeUndefined();
    expect(state.serverCapabilities).toEqual([]); expect(state.builderCatalog).toEqual({});
    expect(state.doorActions).toEqual([]); expect(state.textPolicy).toBeUndefined();
  });
});
