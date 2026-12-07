import contexts from '../state/fixtures/environmentListenerContexts.json';
import { describe, expect, it } from 'vitest';
import { WorldAcousticStore } from './worldAcoustics';
import { worldAcousticsSchema, type WorldAcousticsMessage } from '../network/protocol';

const source = (id: string): WorldAcousticsMessage['upserts'][number] => ({
  id, x: 0, y: 0, z: 0, acousticZoneId: 'floor:0', gain: 1, lowpassHz: 20_000,
  barriers: [{ soundTransmission: 0.25, occlusionLowpassHz: 800, strength: 1,
    phase: { id: 1, state: 'opening', elapsedMs: 0, durationMs: 1000 } }],
});

describe('continuous grid acoustic deltas', () => {
  it('keeps each receipt clock while unrelated sources are changed', () => {
    let time = 0;
    const store = new WorldAcousticStore(() => time);
    store.apply(worldAcousticsSchema.parse({ type: 'world_acoustics', reset: true, upserts: [source('item:a:emit')], removedIds: [] }));
    time = 500;
    store.apply({ type: 'world_acoustics', reset: false, upserts: [source('item:b:emit')], removedIds: [] });
    expect(store.mix('item:a:emit').gain).toBe(0.625);
    expect(store.mix('item:b:emit').gain).toBe(0.25);
    time = 1000;
    expect(store.mix('item:a:emit').gain).toBe(1);
  });

  it('removes entries and resets old worlds, including fully blocked entries', () => {
    const store = new WorldAcousticStore(() => 0);
    const blocked = { ...source('item:a:emit'), gain: 0 };
    store.apply({ type: 'world_acoustics', reset: true, upserts: [blocked, source('item:b:emit')], removedIds: [] });
    expect(store.mix(blocked.id).gain).toBe(0);
    store.apply({ type: 'world_acoustics', reset: false, upserts: [], removedIds: ['item:b:emit'] });
    expect(store.mix('item:b:emit').gain).toBe(0);
    store.apply({ type: 'world_acoustics', reset: true, upserts: [], removedIds: [] });
    expect(store.mix(blocked.id).gain).toBe(0);
    store.clear();
  });
});

it('distinguishes omitted listener context from an explicit context-only clear', () => {
  const store = new WorldAcousticStore(() => 0);
  store.apply(worldAcousticsSchema.parse(contexts.enter));
  expect(store.listenerEnvironmentId).toBe('region:room');
  store.apply({ type: 'world_acoustics', reset: false, upserts: [], removedIds: [] });
  expect(store.listenerEnvironmentId).toBe('region:room');
  store.apply(worldAcousticsSchema.parse(contexts.leave));
  expect(store.listenerEnvironmentId).toBeNull();
});
