import { describe, expect, it } from 'vitest';
import { worldAcousticsSchema } from '../network/protocol';
import fixture from '../state/fixtures/worldAcoustics.json';
import { WorldAcousticPlans } from './worldAcousticPlans';

describe('authoritative world acoustic plans', () => {
  it('consumes an actual server serialized packet and releases session state', () => {
    const plans = new WorldAcousticPlans();
    const packet = worldAcousticsSchema.parse(fixture);
    plans.replace(packet);
    expect(plans.mix('item:source')).toEqual({ gain: 0.5, lowpassHz: 2200 });
    expect(plans.environmentIds(packet.sources[0])).toEqual({ sourceEnvironmentId: 'platform:room', listenerEnvironmentId: null });
    plans.clear();
    expect(plans.mix('item:source').gain).toBe(0);
  });

  it('uses updated server paths for samples still playing after a wall change', () => {
    const plans = new WorldAcousticPlans();
    const initial = { sourceId: 'transient:source', gain: 1, lowpassHz: 20_000, barriers: [] };
    const source = { x: 2, y: 0, z: 0, acousticZoneId: 'floor:0', acousticPlan: initial };
    expect(plans.at(source).gain).toBe(1);
    plans.replace({ type: 'world_acoustics', sources: [{ ...initial, id: initial.sourceId, x: 2, y: 0, z: 0, acousticZoneId: 'floor:0', gain: 0 }] });
    expect(plans.at(source).gain).toBe(0);
    plans.replace({ type: 'world_acoustics', sources: [] });
    expect(plans.at(source).gain).toBe(0);
    expect(plans.environmentIds(source)).toBeUndefined();
  });
});
