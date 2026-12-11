import { EnvironmentProfiles } from '../audio/environmentProfiles';
import { describe, expect, it, vi } from 'vitest';
import { createInitialState, type NamedRegion } from '../state/gameState';
import { createOnMessageHandler } from './messageHandlers';
import { ambianceRegionSchema, incomingMessageSchema, namedRegionSchema } from './protocol';
import { worldReadoutEntrySchema } from './domains/player';

describe('named region synchronization', () => {
  it('decodes a nearest landmark point at a fractional incline position', () => {
    const entry = { id: 'region:room', label: 'Room', x: 2.5, y: -1.2, z: 0.5,
      location: 'Room', direction: 'here', carrying: '', description: 'Room' };
    expect(worldReadoutEntrySchema.parse(entry)).toEqual(entry);
    expect(worldReadoutEntrySchema.safeParse({ ...entry, z: Infinity }).success).toBe(false);
  });
  it('requires signed ordered XYZ bounds for both volume projections', () => {
    const volume = { id: 'room', name: 'Room', startX: -5, startY: -3, startZ: -40, endX: 4, endY: 5, endZ: 20 };
    for (const [schema, source] of [[namedRegionSchema, volume], [ambianceRegionSchema, { ...volume, soundId: 'rain', volume: 50, fadeDistance: 5 }]] as const) {
      expect(schema.parse(source)).toEqual(source);
      for (const invalid of [{ startZ: 21 }, { endZ: -41 }, { startX: 5 }, { endY: -4 }, { startZ: -1000001 }, { endZ: 1.5 }]) {
        expect(schema.safeParse({ ...source, ...invalid }).success).toBe(false);
      }
      const { startZ: _startZ, endZ: _endZ, ...legacy } = source;
      expect(schema.safeParse({ ...legacy, floorZ: 0 }).success).toBe(false);
    }
  });
  it('replaces stale regions on welcome and applies live updates before editor results', async () => {
    const region: NamedRegion = { id: 'studio', name: 'Studio', startZ: 0, endZ: 0, startX: 1, startY: 1, endX: 5, endY: 5 };
    const state = createInitialState();
    state.world.upsert('regions', { ...region, id: 'stale' });
    const element = { classList: { add: vi.fn(), remove: vi.fn() }, focus: vi.fn() };
    const handleRegionActionResult = vi.fn();
    const provided = { environmentProfiles: new EnvironmentProfiles(),
      state, handleRegionActionResult, getWorldGridSize: () => 41,
      peerManager: {},
      dom: { connectButton: element, disconnectButton: element, focusGridButton: element, canvas: element, instructions: element },
    };
    const deps = new Proxy(provided, {
      get: (target, key, receiver) => Reflect.has(target, key) ? Reflect.get(target, key, receiver) : vi.fn(),
    }) as unknown as Parameters<typeof createOnMessageHandler>[0];
    const handler = createOnMessageHandler(deps);
    await handler(incomingMessageSchema.parse({
      type: 'welcome', id: 'self', users: [], regions: [region],
      player: { id: 'self', nickname: 'Builder', x: 1, y: 1, z: 0, facingDeg: 0, acousticZoneId: 'floor:0' },
    }));
    expect([...state.world.regions.values()]).toEqual([region]);
    const renamed = { ...region, name: 'Theater' };
    await handler(incomingMessageSchema.parse({ type: 'region_upsert', region: renamed }));
    handleRegionActionResult.mockImplementation(() => expect(state.world.regions.get(region.id)).toEqual(renamed));
    await handler(incomingMessageSchema.parse({ type: 'region_action_result', ok: true, action: 'update', regionId: region.id, message: 'Theater' }));
    expect(handleRegionActionResult).toHaveBeenCalledOnce();
    await handler(incomingMessageSchema.parse({ type: 'region_remove', regionId: region.id }));
    expect(state.world.regions.size).toBe(0);
  });
});
